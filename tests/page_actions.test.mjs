// Run: node --test tests/page_actions.test.mjs (no Hermes or React needed).
// The page's "in chat" buttons (#21) and the Runs/Findings views, rendered with a minimal hook runtime.
import {test} from 'node:test';
import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';

const read = path => readFileSync(new URL(path, import.meta.url), 'utf8');
const source = read('../ui/page.js');
const {makeMusePage, museDraftText, museComposerDraft, museSummaryText, museRangeNote, musePaceOf, MUSE_PACE, museFenceSummary, museDueToday, museSentToday, museLimitChoices, museLimitMode, museMoney, museReduced, museSubBody, museCalWeeks} =
  new Function(source + '\nreturn {makeMusePage, museDraftText, museComposerDraft, museSummaryText, museRangeNote, musePaceOf, MUSE_PACE, museFenceSummary, museDueToday, museSentToday, museLimitChoices, museLimitMode, museMoney, museReduced, museSubBody, museCalWeeks};')();

// Just enough React to render MusePage, run its effects and click its buttons.
function mount(request, draft, scope = {key: 'host:p', profile: 'p', connection: 'local', label: 'Local · p', current: () => true}, profileAdmin = null, component = null) {
  const states = [], refs = [], effects = [];
  let index = 0, refIndex = 0, effectIndex = 0, dirty = true, tree = null;
  const React = {
    Fragment: 'fragment',
    createElement: (tag, props, ...children) => ({tag, props: props || {}, children: children.flat(Infinity)}),
    useState(init) {
      const k = index++;
      if (!(k in states)) states[k] = typeof init === 'function' ? init() : init;
      return [states[k], v => { const next = typeof v === 'function' ? v(states[k]) : v; if (next !== states[k]) { states[k] = next; dirty = true; } }];
    },
    useRef(init) { const k = refIndex++; if (!(k in refs)) refs[k] = {current: init}; return refs[k]; },
    useEffect(fn, deps) {
      const k = effectIndex++, old = effects[k];
      if (!old || !deps || deps.some((d, i) => d !== old.deps[i])) {
        old?.cleanup?.();
        effects[k] = {deps, cleanup: null, pending: fn};
      }
    },
  };
  const Page = component ? component(React, () => scope) : makeMusePage(React, () => scope, request, draft, profileAdmin);
  async function settle() {
    for (let round = 0; round < 50 && dirty; round++) {
      dirty = false; index = refIndex = effectIndex = 0;
      tree = Page();
      for (const e of effects) if (e?.pending) { const fn = e.pending; e.pending = null; e.cleanup = fn() || null; }
      await new Promise(resolve => setTimeout(resolve, 0));
    }
    return tree;
  }
  return {settle, rerender: () => { dirty = true; }, unmount: () => effects.forEach(e => e?.cleanup?.())};
}

const nodes = (tree, found = []) => {
  for (const n of [tree].flat(Infinity)) if (n && typeof n === 'object') { found.push(n); nodes(n.children, found); }
  return found;
};
const text = node => node.children.map(c => typeof c === 'object' && c ? text(c) : (c === false || c == null ? '' : String(c))).join('');
const buttons = tree => nodes(tree).filter(n => n.tag === 'button');
const click = (tree, label) => {
  const b = buttons(tree).find(n => n.props['aria-label'] === label || text(n) === label);
  assert.ok(b, 'button ' + label + ' among ' + buttons(tree).map(text).join(' | '));
  return b.props.onClick({preventDefault() {}});
};
// v0.9 R14: commitments, open loops and annual dates are Planner (was Goals) sub-tabs; notices stay in Manage. Their lists keep state across the switch.
async function goTo(page, view) {
  let tree = await page.settle();
  if (view === 'Manage') { await click(tree, 'Manage'); return page.settle(); }
  await click(tree, 'Planner');
  tree = await page.settle();
  const tab = nodes(tree).find(n => n.props.role === 'tab' && text(n).replace(/\s*\d+$/, '') === view);
  assert.ok(tab, 'Goals sub-tab ' + view);
  tab.props.onClick();
  return page.settle();
}
const panel = tree => nodes(tree).find(n => n.props.className === 'muse-compose');
const switchInput = tree => nodes(tree).find(n => n.tag === 'input' && n.props.role === 'switch');
const alerts = tree => nodes(tree).filter(n => n.props.role === 'alert');
const manageCard = tree => nodes(tree).find(n => n.props.className === 'muse-card muse-manage');
const flush = () => new Promise(resolve => setTimeout(resolve, 0));
const settingsData = (values = {brief: false}, extra = {}, prefsExtra = {}) => ({
  profile: 'p',
  capabilities: extra.capabilities || {writes: ['brief']},
  preferences: {revision: 'r1', values: {brief: false, ...values}, defaults: {brief: false}, fields: ['brief'],
    parseable: true, valid: true, ...prefsExtra},
});
const deliverySchemas = {
  brief: {type: 'boolean'},
  timed_reminders_quiet_hours: {type: 'boolean'},
  start_hour: {type: 'integer', minimum: 0, maximum: 23},
  end_hour: {type: 'integer', minimum: 0, maximum: 24},
  ordinary_per_day: {type: ['integer', 'null'], minimum: 0, maximum: 50},
  time_sensitive_per_day: {type: ['integer', 'null'], minimum: 0, maximum: 50},
  urgent_per_day: {type: 'integer', minimum: 0, maximum: 50},
  blocked_topics: {type: 'array', items: {type: 'string', maxLength: 100}, maxItems: 50},
  daily_max: {type: ['integer', 'null'], minimum: 0, maximum: 50},
  min_gap_minutes: {type: 'integer', minimum: 0, maximum: 1440},
  bundle_max: {type: 'integer', minimum: 1, maximum: 5},
  topic_pause_after: {type: 'integer', minimum: 0, maximum: 10},
  topic_pause_days: {type: 'integer', minimum: 8, maximum: 90},
};
const settingsFull = ({values = {}, revision = 'r1', writes, fields, prefs} = {}) => {
  const merged = {brief: false, start_hour: 9, end_hour: 22, ordinary_per_day: null,
    time_sensitive_per_day: 3, urgent_per_day: 2, blocked_topics: [], daily_max: 3, min_gap_minutes: 180, bundle_max: 3,
    topic_pause_after: 2, topic_pause_days: 14, ...values};
  return {
    profile: 'p',
    capabilities: {writes: writes || Object.keys(deliverySchemas)},
    preferences: {revision, values: merged, defaults: {brief: false, start_hour: 9, end_hour: 22,
      ordinary_per_day: null, time_sensitive_per_day: 3, urgent_per_day: 2, blocked_topics: [],
      daily_max: 3, min_gap_minutes: 180, bundle_max: 3, topic_pause_after: 2, topic_pause_days: 14},
      fields: fields || deliverySchemas, parseable: true, valid: true, ...(prefs || {})},
  };
};
const savedPrefs = (prefs, changes, revision) => {
  const {expected_revision, ...rest} = changes;
  return {revision, values: {...prefs.values, ...rest}, defaults: prefs.defaults, fields: prefs.fields,
    parseable: true, valid: true};
};
const inputById = (tree, id) => nodes(tree).find(n => n.tag === 'input' && n.props.id === id);
const changeInput = (node, value) => node.props.onChange({target: {value}});
const topicChips = tree => nodes(tree).filter(n => n.props.className === 'muse-chip')
  .map(n => text(n).replace(/✕$/, '').trim());
const unsavedBadge = tree => nodes(tree).find(n => n.props.role === 'status' && text(n) === 'Unsaved changes');
const manageCardByLabel = (tree, label) => nodes(tree).find(n => n.tag === 'section' && n.props['aria-label'] === label);
const rowsIn = (tree, label) => nodes(manageCardByLabel(tree, label)).filter(n => n.tag === 'li');
const rowWith = (tree, label, needle) => rowsIn(tree, label).find(n => text(n).includes(needle));
const buttonIn = (scope, name) => buttons(scope).find(n => n.props['aria-label'] === name || text(n) === name);
const deferred = () => { let resolve, reject; const promise = new Promise((res, rej) => { resolve = res; reject = rej; }); return {promise, resolve, reject}; };
const settingsWrites = writes => settingsData({brief: false}, {capabilities: {writes}});
const cardChildKeys = card => card.children.filter(c => c && typeof c === 'object').map(c => c.props.key).filter(k => k !== undefined);
const assertUniqueKeys = (card, message) => {
  const keys = cardChildKeys(card);
  assert.equal(new Set(keys).size, keys.length, message + ' has duplicate keys: ' + keys.join(', '));
};

const IDEA = {id: 'idea-1', title: 'Try a standing desk', rationale: 'Long sitting', created: 1};
const FINDING = {id: 'finding-1', kind: 'finding', title: 'Claimed it was sent without sending', tag: null,
  rules: ['claim_without_write'], turn: 's1:7', created: 1, expires: 2};
const RUN = {id: 'run-1', job: 'patrol', state: 'degraded', started: 1, ended: 2, items: 2, handled: 1,
  item_kinds: {notice: 2}, observed: 1, found: ['Build failed on main']};
function api(overrides = {}) {
  const data = {feed: [], ideas: [IDEA], goals: [], runs: [RUN], findings: [FINDING], ...overrides};
  return async path => {
    const name = path.slice(1).split(/[/?]/)[0];
    if (name === 'health') return {available: false};
    // Planner opens on the Calendar (1.0.7), so every page that visits it gets an empty month.
    if (name === 'calendar') return {month: '2026-12', today: '2026-12-24', current: true, label: 'Remaining this month', totals: [], monthly_equivalent: [], items: [], upcoming: [], empty: true};
    const items = data[name] || [];
    return {items, total: items.length, next_cursor: null, days: 7};
  };
}

test('the message names the object and asks Muse to read it first', () => {
  assert.equal(museDraftText({id: 'g1', metadata: {title: 'Ship  it'}}, 'goal', 'cancel'),
    'Please cancel Muse goal g1 "Ship it". Read its current state before changing anything.');
  assert.equal(museDraftText({id: 'f1', title: 'costs $& more'}, 'finding', 'dismiss'),
    'Please dismiss Muse finding f1 "costs $& more" as not useful. Read its current state before changing anything.');
  assert.match(museDraftText({id: 'x'}, 'idea', 'unknown'), /^I want to discuss or change Muse idea x\./);
});

test('Desktop drafts only into a focused chat of the same profile and connection, and reports failures', async () => {
  const calls = [];
  const host = (owner, stored, accepted = true) => ({
    state: {focusedSessionOwner: {get: () => owner}, focusedStoredSessionId: {get: () => stored}},
    composer: {insertText: async (id, value) => { calls.push([id, value]); return accepted; }},
  });
  const scope = {profile: 'p', connection: 'local', current: () => true};
  assert.deepEqual(await museComposerDraft(host({profile: 'p', connectionId: 'local'}, 'stored-1'), 'hi', scope), {ok: true});
  assert.deepEqual(calls, [['stored-1', 'hi']], 'addressed to the focused stored session');
  for (const [owner, stored] of [[{profile: 'other', connectionId: 'local'}, 's'], [{profile: 'p', connectionId: 'ssh'}, 's'],
    [{profile: 'p', connectionId: 'local'}, null], [null, 's']]) {
    const result = await museComposerDraft(host(owner, stored), 'hi', scope);
    assert.equal(result.ok, false); assert.ok(result.reason);
  }
  const refused = await museComposerDraft(host({profile: 'p', connectionId: 'local'}, 's', false), 'hi', scope);
  assert.equal(refused.ok, false); assert.ok(refused.reason);
  const moved = await museComposerDraft(host({profile: 'p', connectionId: 'local'}, 's'), 'hi', {...scope, current: () => false});
  assert.equal(moved.ok, false);
  assert.equal(calls.length, 2, 'nothing is inserted when the chat cannot be confirmed');
});

test('Dashboard (no composer): in-chat buttons show the message to copy, and Ideas Dismiss POSTs directly', async () => {
  const calls = [];
  const base = api();
  const request = async (path, scope, options) => {
    calls.push({path, options});
    if (path === '/ideas/idea-1/dismiss') return {result: 'dismissed', id: 'idea-1'};
    return base(path);
  };
  const page = mount(request, null);
  let tree = await page.settle();
  click(tree, 'Ideas');
  tree = await page.settle();
  for (const label of ['Discuss idea in chat', 'Accept idea in chat']) assert.ok(buttons(tree).some(b => text(b) === label), label);
  assert.ok(buttons(tree).some(b => b.props['aria-label'] === 'Dismiss idea: Try a standing desk' && text(b) === 'Dismiss'));
  assert.ok(!buttons(tree).some(b => text(b) === 'Dismiss idea in chat'), 'Ideas have no Dismiss idea in chat button');
  await click(tree, 'Discuss idea in chat');
  tree = await page.settle();
  let box = panel(tree);
  assert.ok(box, 'a click always shows a result');
  assert.match(text(box), /Copy it and paste it/);
  assert.equal(nodes(box).find(n => n.tag === 'textarea').props.value,
    'I want to discuss or change Muse idea idea-1 "Try a standing desk". Read its current state before changing anything.');
  await click(tree, 'Accept idea in chat');
  tree = await page.settle();
  box = panel(tree);
  assert.ok(box, 'a click always shows a result');
  assert.match(text(box), /Copy it and paste it/);
  assert.equal(nodes(box).find(n => n.tag === 'textarea').props.value,
    'I accept Muse idea idea-1 "Try a standing desk"; please take it on. Read its current state before changing anything.');
  assert.ok(buttons(box).some(b => text(b) === 'Copy message'));
  await click(tree, 'Dismiss idea: Try a standing desk');
  tree = await page.settle();
  const posts = calls.filter(c => c.path === '/ideas/idea-1/dismiss');
  assert.equal(posts.length, 1);
  assert.deepEqual(posts[0].options, {method: 'POST'}, 'Dismiss sends a direct POST');
  assert.equal(posts[0].options.body, undefined, 'Dismiss sends no body, not {}');
  assert.equal(panel(tree), undefined, 'Dismiss produces no chat draft panel');
  assert.ok(!text(tree).includes('Try a standing desk'), 'the dismissed idea leaves the list');
  assert.match(text(nodes(tree).find(n => n.props.className === 'muse-empty')), /No ideas yet/);
  assert.match(text(buttons(tree).find(b => b.props['aria-label'] === 'Ideas')), /Ideas0$/, 'the Ideas tab count drops to 0');
  page.unmount();

  const drafts = [];
  const page2 = mount(request, async value => { drafts.push(value); return {ok: true}; });
  tree = await page2.settle();
  await click(tree, 'Ideas');
  tree = await page2.settle();
  await click(tree, 'Dismiss idea: Try a standing desk');
  tree = await page2.settle();
  assert.equal(drafts.length, 0, 'Dismiss does not compose or draft a chat message');
  assert.equal(panel(tree), undefined);
  page2.unmount();
});

test('Ideas Dismiss disables while pending, double-clicks issue one POST, and a failure alerts with Retry', async () => {
  const calls = [];
  const held = deferred();
  let mode = 'hold';
  const base = api();
  const request = async (path, scope, options) => {
    calls.push({path, options});
    if (path === '/ideas/idea-1/dismiss') {
      if (mode === 'hold') { mode = 'ok'; return held.promise; }
      return {result: 'unchanged', id: 'idea-1'};
    }
    return base(path);
  };
  const page = mount(request, null);
  let tree = await page.settle();
  await click(tree, 'Ideas');
  tree = await page.settle();
  const dismissBtn = () => buttonIn(tree, 'Dismiss idea: Try a standing desk');
  const pending = dismissBtn().props.onClick({});
  tree = await page.settle();
  assert.equal(calls.filter(c => c.path === '/ideas/idea-1/dismiss').length, 1);
  assert.equal(dismissBtn().props.disabled, true, 'Dismiss is disabled while pending');
  dismissBtn().props.onClick({});
  tree = await page.settle();
  assert.equal(calls.filter(c => c.path === '/ideas/idea-1/dismiss').length, 1, 'double click while pending issues one POST');
  held.reject(new Error('Network down'));
  await pending;
  tree = await page.settle();
  assert.ok(text(tree).includes('Try a standing desk'), 'the idea stays after a failure');
  let alert = alerts(tree)[0];
  assert.ok(alert, 'inline alert shown near the idea');
  assert.match(text(alert), /Could not dismiss this idea\..*Network down/);
  assert.ok(buttonIn(alert, 'Retry'), 'Retry offered');
  assert.equal(dismissBtn().props.disabled, false, 'Dismiss is re-enabled after a failure');
  await click(alert, 'Retry');
  tree = await page.settle();
  const posts = calls.filter(c => c.path === '/ideas/idea-1/dismiss');
  assert.equal(posts.length, 2, 'Retry issues a second POST');
  assert.deepEqual(posts[1].options, {method: 'POST'});
  assert.equal(posts[1].options.body, undefined);
  assert.ok(!text(tree).includes('Try a standing desk'));
  assert.match(text(nodes(tree).find(n => n.props.className === 'muse-empty')), /No ideas yet/);
  assert.equal(alerts(tree).length, 0);
  page.unmount();
});

test('Ideas Dismiss ignores a late response after the profile changes', async () => {
  const scope = {key: 'host:p', profile: 'p', connection: 'local', label: 'Local · p', current: () => true};
  const held = deferred();
  const pIdea = {id: 'idea-p', title: 'P idea', rationale: 'P', created: 1};
  const qIdea = {id: 'idea-q', title: 'Q idea', rationale: 'Q', created: 1};
  const request = async (path, s) => {
    if (path === '/ideas/idea-p/dismiss') return held.promise;
    if (path === '/health') return {available: false};
    const name = path.slice(1).split(/[/?]/)[0];
    if (name === 'ideas') { const items = s.profile === 'q' ? [qIdea] : [pIdea]; return {items, total: items.length, next_cursor: null}; }
    return {items: [], total: 0, next_cursor: null, days: 7};
  };
  const page = mount(request, null, scope);
  let tree = await page.settle();
  await click(tree, 'Ideas');
  tree = await page.settle();
  const pending = buttonIn(tree, 'Dismiss idea: P idea').props.onClick({});
  tree = await page.settle();
  scope.key = 'host:q'; scope.profile = 'q';
  page.rerender();
  tree = await page.settle();
  assert.ok(text(tree).includes('Q idea'));
  assert.ok(!text(tree).includes('P idea'));
  held.resolve({result: 'dismissed', id: 'idea-p'});
  await pending;
  tree = await page.settle();
  assert.ok(text(tree).includes('Q idea'), 'a late response from the old profile never mutates the new list');
  assert.equal(alerts(tree).length, 0);
  assert.equal(buttonIn(tree, 'Dismiss idea: Q idea').props.disabled, false);
  page.unmount();
});

test('Dismiss resyncs ideas from the first page when next_cursor is non-null', async () => {
  let all = [1, 2, 3, 4].map(n => ({id: 'idea-' + n, title: 'Idea ' + n, rationale: 'R', created: n}));
  const calls = [];
  const request = async (path, scope, options) => {
    calls.push({path, options});
    if (path === '/ideas/idea-1/dismiss' && options) {
      all = all.filter(item => item.id !== 'idea-1');
      return {result: 'dismissed', id: 'idea-1'};
    }
    if (path.startsWith('/goals')) return {items: [], total: 0, next_cursor: null};
    if (path.startsWith('/ideas')) {
      const params = new URLSearchParams(path.split('?')[1]);
      const offset = Number(params.get('cursor') || 0), end = offset + 2;
      const slice = all.slice(offset, end);
      const next = end < all.length ? String(end) : null;
      return {items: slice, total: all.length, next_cursor: next};
    }
    if (path === '/health') return {available: false};
    return {items: [], total: 0, next_cursor: null, days: 7};
  };
  const page = mount(request, null);
  let tree = await page.settle();
  await click(tree, 'Ideas');
  tree = await page.settle();
  const ideaGets = () => calls.filter(c => c.path.startsWith('/ideas?') && !c.options).map(c => c.path);
  assert.deepEqual(ideaGets(), ['/ideas?limit=1', '/ideas?limit=25']);
  assert.ok(text(tree).includes('Idea 1') && text(tree).includes('Idea 2'));
  assert.ok(!text(tree).includes('Idea 3'));
  await click(tree, 'Dismiss idea: Idea 1');
  await flush();
  tree = await page.settle();
  const posts = calls.filter(c => c.path === '/ideas/idea-1/dismiss' && c.options);
  assert.equal(posts.length, 1);
  assert.deepEqual(posts[0].options, {method: 'POST'});
  assert.deepEqual(ideaGets(), ['/ideas?limit=1', '/ideas?limit=25', '/ideas?limit=25'],
    'dismiss with next_cursor refreshes from the first page instead of using the stale cursor');
  assert.ok(ideaGets().every(path => !path.includes('cursor=')), 'no stale cursor was requested');
  assert.ok(!text(tree).includes('Idea 1'));
  assert.ok(text(tree).includes('Idea 2'));
  assert.ok(text(tree).includes('Idea 3'), 'server first page reflects the dismissal');
  assert.equal(buttonIn(tree, 'Load more') !== undefined, true, 'fresh page still has next_cursor');
  await click(tree, 'Load more');
  tree = await page.settle();
  assert.match(ideaGets().at(-1), /cursor=/);
  assert.ok(text(tree).includes('Idea 4'), 'Load more after the resync still reaches the last idea');
  assert.equal(alerts(tree).length, 0);
  page.unmount();
});

test('Dismissing a grouped idea removes only that idea and its empty group disappears', async () => {
  const independent = IDEA;
  const grouped = {id: 'idea-2', title: 'Grouped idea', rationale: 'Related to the goal', goal_id: 'goal-1', created: 1};
  const calls = [];
  const request = async (path, scope, options) => {
    calls.push({path, options});
    if (path === '/ideas/idea-2/dismiss') return {result: 'dismissed', id: 'idea-2'};
    if (path.startsWith('/goals')) return {items: [{id: 'goal-1', title: 'Ship it'}], total: 1, next_cursor: null};
    return api({ideas: [independent, grouped]})(path);
  };
  const page = mount(request, null);
  let tree = await page.settle();
  await click(tree, 'Ideas');
  tree = await page.settle();
  const section = label => nodes(tree).find(n => n.tag === 'section' && n.props['aria-label'] === label);
  assert.ok(section('Ship it'), 'grouped idea card is shown');
  assert.ok(text(section('Ship it')).includes('Grouped idea'));
  await click(tree, 'Dismiss idea: Grouped idea');
  tree = await page.settle();
  assert.equal(calls.filter(c => c.path === '/ideas/idea-2/dismiss').length, 1);
  assert.equal(section('Ship it'), undefined, 'empty group disappears');
  assert.ok(text(section('Independent ideas')).includes('Try a standing desk'));
  assert.ok(!text(tree).includes('Grouped idea'));
  assert.match(text(buttons(tree).find(b => b.props['aria-label'] === 'Ideas')), /Ideas1$/);
  page.unmount();
});

test('Desktop: a draft the chat accepted is confirmed; a refused one falls back to copy with the reason', async () => {
  for (const [result, expect] of [[{ok: true}, /Added to your chat/], [{ok: false, reason: 'No chat of this profile is open next to this page.'}, /No chat of this profile.*Copy it/]]) {
    const sent = [];
    const page = mount(api(), async value => { sent.push(value); return result; });
    let tree = await page.settle();
    click(tree, 'Findings');
    tree = await page.settle();
    await click(tree, 'Mark useful in chat');
    tree = await page.settle();
    assert.match(text(panel(tree)), expect);
    assert.equal(sent.length, 1);
    assert.match(sent[0], /^Please mark Muse finding finding-1 /);
    assert.equal(buttons(panel(tree)).some(b => text(b) === 'Copy message'), !result.ok);
    page.unmount();
  }
});

test('Runs and Findings list what background jobs did and what the review found; empty states explain', async () => {
  let page = mount(api(), null);
  let tree = await page.settle();
  click(tree, 'Runs');
  tree = await page.settle();
  const runs = text(nodes(tree).find(n => n.props['aria-label'] === 'Recent runs'));
  for (const part of ['Patrol', 'Partly done', 'Handled 1 of 2 (2 notices)', 'Observed 1 source item: Build failed on main']) assert.ok(runs.includes(part), part);
  click(tree, 'Findings');
  tree = await page.settle();
  const findings = text(nodes(tree).find(n => n.props['aria-label'] === 'Open findings'));
  for (const part of ['Claimed it was sent without sending', 'Agent gap', 'claimed done without a write', 'Turn s1:7']) assert.ok(findings.includes(part), part);
  page.unmount();
  page = mount(api({runs: [], findings: []}), null);
  tree = await page.settle();
  click(tree, 'Runs');
  tree = await page.settle();
  assert.match(text(nodes(tree).find(n => n.props.className === 'muse-empty')), /No runs in the last 7 days.*nothing to do/);
  click(tree, 'Findings');
  tree = await page.settle();
  assert.match(text(nodes(tree).find(n => n.props.className === 'muse-empty')), /No open findings.*14 days/);
  page.unmount();
});

test('Runs list a project research run with its job label and Why button', async () => {
  const page = mount(api({runs: [{...RUN, id: 'run-research', job: 'research'}]}), null);
  let tree = await page.settle();
  click(tree, 'Runs');
  tree = await page.settle();
  assert.ok(text(nodes(tree).find(n => n.props['aria-label'] === 'Recent runs')).includes('Project research'));
  assert.ok(buttons(tree).some(b => b.props['aria-label'] === 'Why trace for Project research'));
  page.unmount();
});

test('Why trace: list rows and article load readable fields, close and tab switch clear it', async () => {
  const trace = id => ({
    shell: {id, kind: 'idea', natural_key: 'n:' + id, state: 'active', state_since: 1700000000, deadline: null,
      attempts: 1, version: 3, updated: 1700000100},
    events: [{at: 1700000000, from_state: 'new', to_state: 'active', reason: 'intake:saved'}],
    events_truncated: true,
    origin: {packet_id: 'intake:1:1', item_ref: 'i1'},
    packet: {id: 'intake:1:1', job: 'intake', state: 'submitted', issued_at: 1700000000},
    item: {rule: 'newsletter', do: 'tell', thread: 't1', goal: 'goal-1', assignment: null},
    result: {verdict: 'send', text: 'A readable result'},
    live_notice: {id: 'notice-1', natural_key: 'weak:x', state: 'scheduled', kind: 'tell', topic: 'news',
      title: 'Live title', text: 'Live text'},
    keys: ['alias:1'], supersedes: 'old-notice', superseded_by: null,
    priority: 'urgent', requested_priority: 'ordinary', kind: 'ask', topic: 'news',
    next_eligible: 1700000200, verified_at: 1700000050, dispatched_at: null, sent_at: null,
    delivery_key: 'dk-1', job_id: 'job-1', execution_id: 'exec-1', receipt: {outcome: 'sent', reason: 'ok'}, retries: 1,
  });
  const whyCalls = [];
  const base = api({feed: [{id: 'feed-1', title: 'Article title', why: 'Blurb', created: 1, source_count: 1}]});
  const request = async path => {
    if (path.startsWith('/why/')) {
      whyCalls.push(path);
      return trace(decodeURIComponent(path.slice('/why/'.length)));
    }
    if (path.startsWith('/feed/feed-1')) return {kind: 'feed', id: 'feed-1', revision: 'r1',
      metadata: {title: 'Article title', created: 1, sources: []}, body: 'Article body', next_offset: null};
    return base(path);
  };
  const whyBox = tree => nodes(tree).find(n => n.props.className === 'muse-why');
  const page = mount(request, null);
  let tree = await page.settle();
  click(tree, 'Ideas');
  tree = await page.settle();
  assert.ok(buttons(tree).some(b => b.props['aria-label'] === 'Why trace for Try a standing desk'));
  await click(tree, 'Why');
  tree = await page.settle();
  assert.equal(whyCalls.at(-1), '/why/idea-1');
  let shown = text(whyBox(tree));
  for (const part of ['Kind', 'idea', 'State', 'active', 'Natural key', 'n:idea-1', 'State since',
    'Origin', 'intake:1:1', 'i1', 'Packet', 'Job', 'intake', 'Rule', 'newsletter', 'Action', 'tell',
    'Thread', 't1', 'Goal', 'goal-1', 'Result', 'verdict', 'A readable result', 'Priority', 'urgent',
    'Requested priority', 'Delivery key', 'dk-1', 'Receipt', 'outcome', 'sent', 'reason', 'ok', 'Retries',
    'Live notice', 'Live title', 'Live text', 'Recent events', 'new → active', 'intake:saved',
    'Older events were omitted.'])
    assert.ok(shown.includes(part), part);
  assert.ok(!shown.includes('{"shell"'), 'renders readable fields, not raw JSON');
  assert.ok(!shown.includes('{"outcome"'), 'receipt object renders as readable pairs');
  await click(tree, 'Close');
  tree = await page.settle();
  assert.equal(whyBox(tree), undefined);

  click(tree, 'Runs');
  tree = await page.settle();
  assert.ok(buttons(tree).some(b => b.props['aria-label'] === 'Why trace for Patrol'));
  await click(tree, 'Why');
  tree = await page.settle();
  assert.equal(whyCalls.at(-1), '/why/run-1');
  assert.ok(whyBox(tree));
  click(tree, 'Findings');
  tree = await page.settle();
  assert.equal(whyBox(tree), undefined, 'switching tabs clears the trace');
  assert.ok(buttons(tree).some(b => b.props['aria-label'] === 'Why trace for Claimed it was sent without sending'));
  await click(tree, 'Why');
  tree = await page.settle();
  assert.equal(whyCalls.at(-1), '/why/finding-1');
  assert.ok(whyBox(tree));

  click(tree, 'Feed');
  tree = await page.settle();
  const articleRow = buttons(tree).find(b => b.props.className === 'muse-row' && text(b).includes('Article title'));
  await articleRow.props.onClick();
  tree = await page.settle();
  await click(tree, 'Why trace');
  tree = await page.settle();
  assert.equal(whyCalls.at(-1), '/why/feed-1');
  assert.ok(whyBox(tree), 'article shows the trace');
  await click(tree, '← Back to list');
  tree = await page.settle();
  assert.equal(whyBox(tree), undefined, 'closing the article clears the trace');
  page.unmount();
});

test('Why trace: 404 has no Retry, errors retry, and a stale response never renders', async () => {
  let mode = '404', calls = 0, release;
  const base = api();
  const request = async path => {
    if (path.startsWith('/why/')) {
      calls++;
      if (mode === '404') { const e = new Error('Not Found'); e.status = 404; throw e; }
      if (mode === 'error') throw new Error('Network down');
      if (mode === 'inner404') throw new Error('GET /why/404abc failed: 500');
      if (mode === 'slow') return new Promise(resolve => { release = resolve; });
      const id = decodeURIComponent(path.slice('/why/'.length));
      return {shell: {id, kind: 'run', natural_key: 'n:' + id, state: 'ok', state_since: 1, attempts: 1,
        version: 1, updated: 2}, events: [], events_truncated: false, origin: null, packet: null, item: null,
        result: null, live_notice: null, keys: [], supersedes: null, superseded_by: null};
    }
    return base(path);
  };
  const whyBox = tree => nodes(tree).find(n => n.props.className === 'muse-why');
  const page = mount(request, null);
  let tree = await page.settle();
  click(tree, 'Runs');
  tree = await page.settle();
  await click(tree, 'Why');
  tree = await page.settle();
  assert.ok(text(whyBox(tree)).includes('No trace available for this item.'));
  assert.ok(!buttons(whyBox(tree)).some(b => text(b) === 'Retry'), 'no Retry on 404');
  await click(tree, 'Close');
  tree = await page.settle();
  assert.equal(whyBox(tree), undefined);

  mode = 'error';
  await click(tree, 'Why');
  tree = await page.settle();
  assert.match(text(whyBox(tree)), /Could not load the trace/);
  assert.ok(buttons(whyBox(tree)).some(b => text(b) === 'Retry'));
  mode = 'ok';
  await click(tree, 'Retry');
  tree = await page.settle();
  assert.ok(text(whyBox(tree)).includes('run-1'));
  assert.ok(text(whyBox(tree)).includes('No origin recorded.'));
  assert.ok(text(whyBox(tree)).includes('No live notice.'));
  assert.ok(!buttons(whyBox(tree)).some(b => text(b) === 'Retry'));

  await click(tree, 'Close');
  tree = await page.settle();
  mode = 'inner404';
  await click(tree, 'Why');
  tree = await page.settle();
  assert.match(text(whyBox(tree)), /Could not load the trace/, 'interior 404 text is not a 404 status');
  assert.ok(!text(whyBox(tree)).includes('No trace available'));
  assert.ok(buttons(whyBox(tree)).some(b => text(b) === 'Retry'));

  mode = 'slow';
  await click(tree, 'Close');
  tree = await page.settle();
  const pending = click(tree, 'Why');
  click(tree, 'Findings');
  tree = await page.settle();
  assert.equal(whyBox(tree), undefined);
  release({shell: {id: 'run-1', kind: 'run', state: 'ok'}, events: []});
  await pending;
  tree = await page.settle();
  assert.equal(whyBox(tree), undefined, 'stale response ignored after switching tabs');
  assert.equal(calls, 5);
  page.unmount();
});

test('Why trace: goal detail asks for the goal:<slug> entity id', async () => {
  const whyCalls = [];
  const base = api({goals: [{id: 'ship-it', title: 'Ship it', status: 'active'}]});
  const request = async path => {
    if (path.startsWith('/why/')) {
      whyCalls.push(path);
      return {shell: {id: 'goal:ship-it', kind: 'goal', natural_key: 'goal:ship-it', state: 'active',
        state_since: 1, attempts: 1, version: 1, updated: 2}, events: [], events_truncated: false,
        origin: null, packet: null, item: null, result: null, live_notice: null, keys: [], supersedes: null,
        superseded_by: null};
    }
    if (path.startsWith('/goals/ship-it')) return {kind: 'goal', id: 'ship-it', revision: 'r1',
      metadata: {title: 'Ship it', status: 'active'}, body: 'body', next_offset: null};
    return base(path);
  };
  const page = mount(request, null);
  let tree = await goTo(page, 'Goals');
  const goalRow = buttons(tree).find(b => b.props.className === 'muse-row' && text(b).includes('Ship it'));
  assert.ok(goalRow);
  await goalRow.props.onClick();
  tree = await page.settle();
  await click(tree, 'Why trace');
  tree = await page.settle();
  assert.deepEqual(whyCalls, ['/why/goal%3Aship-it']);
  assert.equal(decodeURIComponent(whyCalls[0].slice('/why/'.length)), 'goal:ship-it');
  const box = nodes(tree).find(n => n.props.className === 'muse-why');
  assert.ok(box);
  assert.ok(text(box).includes('goal:ship-it'));
  page.unmount();
});

test('Why trace: a scope change clears it and a stale response cannot render after scope.current() turns false', async () => {
  const whyBox = tree => nodes(tree).find(n => n.props.className === 'muse-why');
  const base = api();
  let hold = false, release;
  const request = async path => {
    if (path.startsWith('/why/')) {
      if (hold) return new Promise(resolve => { release = resolve; });
      return {shell: {id: 'run-1', kind: 'run', natural_key: 'n:run-1', state: 'ok', state_since: 1,
        attempts: 1, version: 1, updated: 2}, events: [], events_truncated: false, origin: null, packet: null,
        item: null, result: null, live_notice: null, keys: [], supersedes: null, superseded_by: null};
    }
    return base(path);
  };
  const scope = {key: 'host:p', profile: 'p', connection: 'local', label: 'Local · p', current: () => true};
  let page = mount(request, null, scope);
  let tree = await page.settle();
  click(tree, 'Runs');
  tree = await page.settle();
  await click(tree, 'Why');
  tree = await page.settle();
  assert.ok(text(whyBox(tree)).includes('run-1'));
  scope.key = 'host:q'; scope.profile = 'q';
  page.rerender();
  tree = await page.settle();
  assert.equal(whyBox(tree), undefined, 'changing profile/connection clears the open trace');
  page.unmount();

  hold = true;
  const scope2 = {key: 'host:p', profile: 'p', connection: 'local', label: 'Local · p', current: () => true};
  page = mount(request, null, scope2);
  tree = await page.settle();
  click(tree, 'Runs');
  tree = await page.settle();
  const waiting = click(tree, 'Why');
  tree = await page.settle();
  assert.ok(text(whyBox(tree)).includes('Loading trace…'));
  scope2.current = () => false;
  release({shell: {id: 'run-1', kind: 'run', state: 'ok'}, events: []});
  await waiting;
  page.rerender();
  tree = await page.settle();
  const shown = text(tree);
  assert.ok(!shown.includes('Natural key') && !shown.includes('No origin recorded.'),
    'a response arriving after scope.current() turns false never renders');
  page.unmount();
});


test('Manage tab loads settings with a loading status, fetches no list, and renders the Daily brief card', async () => {
  const calls = [];
  let release;
  const base = api();
  const request = async (path, scope, options) => {
    calls.push({path, scope, options});
    if (path === '/settings') return new Promise(resolve => { release = resolve; });
    return base(path);
  };
  const page = mount(request, null);
  let tree = await page.settle();
  assert.deepEqual(buttons(tree).filter(b => b.props.className === 'muse-tab').map(b => b.props['aria-label']),
    ['Feed', 'Ideas', 'Planner', 'Runs', 'Findings', 'Manage']);
  calls.length = 0;
  await click(tree, 'Manage');
  tree = await page.settle();
  const settingsCalls = calls.filter(c => c.path === '/settings');
  assert.equal(settingsCalls.length, 1);
  assert.equal(settingsCalls[0].options, undefined);
  assert.ok(!calls.some(c => c.path.startsWith('/manage')), 'Manage tab never requests a list');
  assert.ok(nodes(tree).some(n => n.props.role === 'status' && text(n) === 'Loading settings…'));
  assert.equal(switchInput(tree), undefined);
  assert.equal(manageCard(tree), undefined);
  release(settingsData());
  await flush();
  tree = await page.settle();
  assert.ok(manageCard(tree));
  assert.ok(switchInput(tree));
  page.unmount();
});

test('Daily brief switch is labelled, described, and reflects only a strict true value', async () => {
  for (const [value, checked] of [[false, false], [true, true], ['yes', false]]) {
    const request = async path => path === '/settings' ? settingsData({brief: value}) : api()(path);
    const page = mount(request, null);
    let tree = await page.settle();
    await click(tree, 'Manage');
    tree = await page.settle();
    const input = switchInput(tree);
    assert.ok(input);
    assert.equal(input.props.type, 'checkbox');
    assert.equal(input.props.checked, checked);
    assert.equal(input.props.disabled, false);
    const label = nodes(tree).find(n => n.tag === 'label' && nodes(n).includes(input));
    assert.ok(label, 'switch is inside a label');
    assert.match(text(label), /Daily brief/);
    assert.match(text(label), checked ? /On/ : /Off/);
    const desc = nodes(tree).find(n => n.props.id === input.props['aria-describedby']);
    assert.ok(desc);
    assert.match(text(desc), /daily brief/i);
    page.unmount();
  }
});

test('Toggling Daily brief PUTs with the shared revision, disables while pending, and advances the revision', async () => {
  const calls = [];
  let releasePut;
  let revision = 'r1', brief = false;
  const request = async (path, scope, options) => {
    calls.push({path, scope, options});
    if (path === '/settings') return settingsData({brief}, {}, {revision});
    if (path === '/preferences') {
      return new Promise(resolve => {
        releasePut = () => {
          revision = 'r2';
          brief = options.body.brief;
          resolve({preferences: {revision, values: {brief}, defaults: {brief: false}, fields: ['brief'],
            parseable: true, valid: true}});
        };
      });
    }
    return api()(path);
  };
  const page = mount(request, null);
  let tree = await page.settle();
  await click(tree, 'Manage');
  tree = await page.settle();
  const first = switchInput(tree);
  assert.equal(first.props.checked, false);
  first.props.onChange({target: {checked: true}});
  first.props.onChange({target: {checked: true}});
  tree = await page.settle();
  let puts = calls.filter(c => c.path === '/preferences');
  assert.equal(puts.length, 1, 'double fire while pending issues one PUT');
  assert.deepEqual(puts[0].options, {method: 'PUT', body: {expected_revision: 'r1', brief: true}});
  assert.equal(switchInput(tree).props.disabled, true);
  assert.equal(manageCard(tree).props['aria-busy'], true);
  releasePut();
  await flush();
  tree = await page.settle();
  assert.equal(switchInput(tree).props.checked, true);
  assert.equal(switchInput(tree).props.disabled, false);
  assert.equal(manageCard(tree).props['aria-busy'], undefined);
  switchInput(tree).props.onChange({target: {checked: false}});
  tree = await page.settle();
  puts = calls.filter(c => c.path === '/preferences');
  assert.equal(puts.length, 2);
  assert.deepEqual(puts[1].options.body, {expected_revision: 'r2', brief: false});
  releasePut();
  await flush();
  tree = await page.settle();
  assert.equal(switchInput(tree).props.checked, false);
  page.unmount();
});

test('Manage shows an alert and Retry when settings fail to load', async () => {
  let fail = true, gets = 0;
  const base = api();
  const request = async path => {
    if (path === '/settings') {
      gets++;
      if (fail) throw Object.assign(new Error('Backend down'), {status: 500});
      return settingsData();
    }
    return base(path);
  };
  const page = mount(request, null);
  let tree = await page.settle();
  await click(tree, 'Manage');
  tree = await page.settle();
  const shown = alerts(tree).map(text);
  assert.equal(shown.length, 1);
  assert.match(shown[0], /Could not load settings\./);
  assert.match(shown[0], /Backend down/);
  assert.equal(switchInput(tree), undefined);
  assert.equal(manageCard(tree), undefined);
  fail = false;
  await click(tree, 'Retry');
  tree = await page.settle();
  assert.equal(gets, 2);
  assert.ok(switchInput(tree));
  assert.equal(alerts(tree).length, 0);
  page.unmount();
});

test('Manage refuses invalid or unparseable preferences without guessed controls and only hints chat when parseable', async () => {
  for (const [prefs, chatHint] of [
    [{parseable: false, valid: false, error: 'Bad header JSON'}, false],
    [{parseable: true, valid: false, error: 'ordinary_per_day must be a number'}, true]]) {
    const request = async path => path === '/settings' ? settingsData({brief: true}, {}, prefs) : api()(path);
    const page = mount(request, null);
    let tree = await page.settle();
    await click(tree, 'Manage');
    tree = await page.settle();
    const shown = alerts(tree).map(text);
    assert.equal(shown.length, 1);
    assert.match(shown[0], /Muse preferences are invalid or unreadable/);
    assert.match(shown[0], chatHint
      ? /Fix PROACTIVE_PREFERENCES\.md in this profile or change preferences in chat\./
      : /Fix PROACTIVE_PREFERENCES\.md in this profile\./);
    assert.equal(/change preferences in chat/.test(shown[0]), chatHint, 'chat hint only for parseable preferences');
    assert.match(shown[0], /No notice is sent until this is fixed\./);
    assert.match(shown[0], /Set the field named below to a valid value, or delete it/);
    assert.ok(shown[0].includes(prefs.error), 'the server error that names the field is shown');
    assert.equal(switchInput(tree), undefined);
    assert.equal(manageCard(tree), undefined);
    assert.ok(!text(tree).includes('Daily brief'));
    page.unmount();
  }
});

test('A 409 conflict shows Changed elsewhere with Reload, and Reload fetches fresh values', async () => {
  let brief = false, revision = 'r1', gets = 0;
  const base = api();
  const request = async (path, scope, options) => {
    if (path === '/settings') { gets++; return settingsData({brief}, {}, {revision}); }
    if (path === '/preferences') {
      assert.equal(options.method, 'PUT');
      const err = new Error('Conflict');
      err.status = 409;
      err.detail = {code: 'revision_conflict', message: 'stale revision', current_revision: 'r2'};
      throw err;
    }
    return base(path);
  };
  const page = mount(request, null);
  let tree = await page.settle();
  await click(tree, 'Manage');
  tree = await page.settle();
  switchInput(tree).props.onChange({target: {checked: true}});
  tree = await page.settle();
  const shown = alerts(tree).map(text);
  assert.equal(shown.length, 1);
  assert.match(shown[0], /Changed elsewhere/);
  assert.equal(switchInput(tree).props.disabled, true, 'switch stays disabled until reload');
  assert.equal(switchInput(tree).props.checked, false, 'last known value is shown, not a guess');
  brief = true; revision = 'r2';
  await click(tree, 'Reload');
  tree = await page.settle();
  assert.equal(gets, 2);
  assert.equal(switchInput(tree).props.checked, true);
  assert.equal(switchInput(tree).props.disabled, false);
  assert.equal(alerts(tree).length, 0);
  page.unmount();
});

test('A 409 invalid_metadata save error shows the server message and Reload re-fetches settings', async () => {
  let gets = 0, unreadable = false;
  const base = api();
  const request = async (path, scope, options) => {
    if (path === '/settings') {
      gets++;
      return unreadable
        ? settingsData({brief: false}, {}, {parseable: false, valid: false, error: 'Unreadable preferences header'})
        : settingsData({brief: false});
    }
    if (path === '/preferences') {
      assert.equal(options.method, 'PUT');
      const err = new Error('Invalid metadata');
      err.status = 409;
      err.detail = {code: 'invalid_metadata', message: 'Preferences metadata is invalid'};
      throw err;
    }
    return base(path);
  };
  const page = mount(request, null);
  let tree = await page.settle();
  await click(tree, 'Manage');
  tree = await page.settle();
  switchInput(tree).props.onChange({target: {checked: true}});
  tree = await page.settle();
  const shown = alerts(tree).map(text);
  assert.equal(shown.length, 1);
  assert.match(shown[0], /Could not save settings\./);
  assert.match(shown[0], /Preferences metadata is invalid/);
  assert.ok(!shown[0].includes('Changed elsewhere'));
  const alertButtons = () => buttons(alerts(tree)[0]).map(text);
  assert.ok(alertButtons().includes('Reload'));
  assert.ok(!alertButtons().includes('Retry'));
  unreadable = true;
  await click(tree, 'Reload');
  tree = await page.settle();
  assert.equal(gets, 2);
  const after = alerts(tree).map(text);
  assert.equal(after.length, 1);
  assert.match(after[0], /Muse preferences are invalid or unreadable/);
  assert.match(after[0], /Fix PROACTIVE_PREFERENCES\.md in this profile\./);
  assert.ok(!after[0].includes('change preferences in chat'));
  assert.equal(switchInput(tree), undefined);
  page.unmount();
});

test('Dashboard SDK ApiError body shapes classify invalid_metadata vs revision_conflict 409s', async () => {
  const sdkError = body => Object.assign(new Error('x'), {status: 409, body});
  const serverMessage = 'PROACTIVE_PREFERENCES.md metadata is invalid; notices wait until it is repaired';
  for (const body of [
    {detail: {code: 'invalid_metadata', message: serverMessage}},
    JSON.stringify({detail: {code: 'invalid_metadata', message: serverMessage}}),
  ]) {
    let gets = 0, unreadable = false;
    const base = api();
    const request = async (path, scope, options) => {
      if (path === '/settings') {
        gets++;
        return unreadable
          ? settingsData({brief: false}, {}, {parseable: false, valid: false, error: 'Unreadable preferences header'})
          : settingsData({brief: false});
      }
      if (path === '/preferences') {
        assert.equal(options.method, 'PUT');
        throw sdkError(body);
      }
      return base(path);
    };
    const page = mount(request, null);
    let tree = await page.settle();
    await click(tree, 'Manage');
    tree = await page.settle();
    switchInput(tree).props.onChange({target: {checked: true}});
    tree = await page.settle();
    const shown = alerts(tree).map(text);
    assert.equal(shown.length, 1);
    assert.match(shown[0], /PROACTIVE_PREFERENCES\.md metadata is invalid; notices wait until it is repaired/);
    assert.ok(!shown[0].includes('Changed elsewhere'));
    assert.ok(buttons(alerts(tree)[0]).some(b => text(b) === 'Reload'));
    assert.ok(!buttons(alerts(tree)[0]).some(b => text(b) === 'Retry'));
    unreadable = true;
    await click(tree, 'Reload');
    tree = await page.settle();
    assert.equal(gets, 2);
    assert.match(alerts(tree).map(text)[0], /Muse preferences are invalid or unreadable/);
    assert.equal(switchInput(tree), undefined);
    page.unmount();
  }

  for (const body of [
    {detail: {code: 'revision_conflict', message: 'stale revision', current_revision: 'r2'}},
    JSON.stringify({detail: {code: 'revision_conflict', message: 'stale revision', current_revision: 'r2'}}),
  ]) {
    const base = api();
    const request = async (path, scope, options) => {
      if (path === '/settings') return settingsData({brief: false});
      if (path === '/preferences') {
        assert.equal(options.method, 'PUT');
        throw sdkError(body);
      }
      return base(path);
    };
    const page = mount(request, null);
    let tree = await page.settle();
    await click(tree, 'Manage');
    tree = await page.settle();
    switchInput(tree).props.onChange({target: {checked: true}});
    tree = await page.settle();
    const shown = alerts(tree).map(text);
    assert.equal(shown.length, 1);
    assert.match(shown[0], /Changed elsewhere/);
    assert.ok(buttons(alerts(tree)[0]).some(b => text(b) === 'Reload'));
    assert.equal(switchInput(tree).props.disabled, true);
    page.unmount();
  }
});

test('Desktop IPC errors carrying status and JSON only in message still classify 409 conflict and invalid_metadata', async () => {
  for (const [code, message, expected] of [
    ['revision_conflict', 'stale revision', /Changed elsewhere/],
    ['invalid_metadata', 'PROACTIVE_PREFERENCES.md metadata is invalid', /PROACTIVE_PREFERENCES\.md metadata is invalid/],
  ]) {
    const base = api();
    const request = async (path, scope, options) => {
      if (path === '/settings') return settingsData({brief: false});
      if (path === '/preferences') {
        const json = JSON.stringify({detail: {code, message, current_revision: 'r2'}});
        throw new Error("Error invoking remote method 'hermes:api': Error: 409: " + json);
      }
      return base(path);
    };
    const page = mount(request, null);
    let tree = await page.settle();
    await click(tree, 'Manage');
    tree = await page.settle();
    switchInput(tree).props.onChange({target: {checked: true}});
    tree = await page.settle();
    const shown = alerts(tree).map(text);
    assert.equal(shown.length, 1);
    assert.match(shown[0], expected);
    assert.ok(!shown[0].includes('Error invoking remote method'), code + ' hides raw IPC text');
    assert.ok(buttons(alerts(tree)[0]).some(b => text(b) === 'Reload'), code + ' offers Reload');
    assert.ok(!buttons(alerts(tree)[0]).some(b => text(b) === 'Retry'), code + ' does not offer Retry');
    page.unmount();
  }
});

test('Other save errors show Retry and resubmit the intended change with the same revision', async () => {
  let attempts = 0;
  const base = api();
  const request = async (path, scope, options) => {
    if (path === '/settings') return settingsData();
    if (path === '/preferences') {
      attempts++;
      if (attempts === 1) {
        const err = new Error('HTTP 500');
        err.detail = {message: 'Disk full'};
        throw err;
      }
      assert.deepEqual(options.body, {expected_revision: 'r1', brief: true});
      return {preferences: {revision: 'r9', values: {brief: true}, defaults: {brief: false}, fields: ['brief'],
        parseable: true, valid: true}};
    }
    return base(path);
  };
  const page = mount(request, null);
  let tree = await page.settle();
  await click(tree, 'Manage');
  tree = await page.settle();
  switchInput(tree).props.onChange({target: {checked: true}});
  tree = await page.settle();
  const shown = alerts(tree).map(text);
  assert.equal(shown.length, 1);
  assert.match(shown[0], /Could not save settings\./);
  assert.match(shown[0], /Disk full/);
  assert.equal(switchInput(tree).props.disabled, false, 'switch re-enabled after a normal failure');
  await click(tree, 'Retry');
  tree = await page.settle();
  assert.equal(attempts, 2);
  assert.equal(switchInput(tree).props.checked, true);
  assert.equal(alerts(tree).length, 0);
  page.unmount();
});

test('Changing profile or leaving Manage clears settings and ignores stale responses', async () => {
  const calls = [];
  let releaseP;
  const base = api();
  const scope = {key: 'host:p', profile: 'p', connection: 'local', label: 'Local · p', current: () => true};
  const request = async (path, s) => {
    calls.push({path, profile: s.profile});
    if (path === '/settings') {
      if (s.profile === 'p' && !releaseP) return new Promise(resolve => { releaseP = resolve; });
      return settingsData({brief: s.profile === 'q'});
    }
    return base(path);
  };
  const page = mount(request, null, scope);
  let tree = await page.settle();
  await click(tree, 'Manage');
  tree = await page.settle();
  assert.ok(nodes(tree).some(n => n.props.role === 'status' && text(n) === 'Loading settings…'));
  scope.key = 'host:q'; scope.profile = 'q';
  page.rerender();
  tree = await page.settle();
  assert.equal(switchInput(tree).props.checked, true, 'new profile loads its own settings');
  releaseP(settingsData({brief: false}, {}, {revision: 'old'}));
  await flush();
  tree = await page.settle();
  assert.equal(switchInput(tree).props.checked, true, 'late response from the old profile is ignored');

  await click(tree, 'Findings');
  tree = await page.settle();
  assert.equal(switchInput(tree), undefined);
  assert.equal(manageCard(tree), undefined);
  const before = calls.filter(c => c.path === '/settings').length;
  await click(tree, 'Manage');
  tree = await page.settle();
  assert.equal(calls.filter(c => c.path === '/settings').length, before + 1, 're-entering Manage reloads settings');
  assert.ok(switchInput(tree));
  page.unmount();
});

test('Manage hides the Daily brief card when the server does not allow writing it', async () => {
  for (const capabilities of [{writes: ['start_hour']}, {}]) {
    const request = async path => path === '/settings'
      ? settingsData({brief: true}, {capabilities}) : api()(path);
    const page = mount(request, null);
    let tree = await page.settle();
    await click(tree, 'Manage');
    tree = await page.settle();
    assert.equal(switchInput(tree), undefined);
    assert.equal(manageCard(tree), undefined);
    assert.equal(alerts(tree).length, 0);
    assert.ok(!text(tree).includes('Daily brief'));
    page.unmount();
  }
});

// 1.0.7: Subscription currency in Settings, a select over the add-subscription list plus the saved value, saved with the How much Save.
test('Settings: Subscription currency renders a labelled select prefilled with the saved value and Save sends subscription_currency', async () => {
  const fields = {...deliverySchemas, subscription_currency: {type: 'string', maxLength: 3}};
  const initial = settingsFull({values: {subscription_currency: 'CHF'}, fields}).preferences;
  const bodies = [];
  const request = async (path, scope, opts) => {
    if (path === '/preferences') { bodies.push(opts.body); return {preferences: savedPrefs(initial, opts.body, 'r2')}; }
    if (path === '/settings') return {profile: 'p', capabilities: {writes: Object.keys(fields)}, preferences: initial};
    return api()(path);
  };
  const page = mount(request, null);
  let tree = await page.settle();
  await click(tree, 'Manage');
  tree = await page.settle();
  const select = () => nodes(tree).find(n => n.tag === 'select' && n.props.id === 'muse-pref-subscription_currency');
  assert.ok(select(), 'the currency control renders');
  assert.equal(select().props['aria-label'], 'Subscription currency');
  assert.equal(select().props.value, 'CHF', 'prefilled with the saved value');
  assert.deepEqual(nodes(select()).filter(n => n.tag === 'option').map(text).slice(0, 5), ['CHF', 'USD', 'EUR', 'GBP', 'AED'], 'the saved value first, then the most used');
  assert.ok(nodes(select()).filter(n => n.tag === 'option').map(text).includes('KRW'), 'the whole ISO 4217 list is offered');
  assert.ok(text(tree).includes('Used when a subscription has no currency. Totals are never converted.'));
  select().props.onChange({target: {value: 'EUR'}});
  tree = await page.settle();
  assert.deepEqual(nodes(select()).filter(n => n.tag === 'option').map(text).slice(0, 5), ['EUR', 'CHF', 'USD', 'GBP', 'AED'], 'the saved value stays pickable while a draft differs');
  await click(tree, 'Save');
  tree = await page.settle();
  assert.deepEqual(bodies, [{expected_revision: 'r1', subscription_currency: 'EUR'}]);
  assert.equal(select().props.value, 'EUR');
  page.unmount();
});

test('Proactive delivery Save sends only changed fields with the shared revision, then clears drafts and advances the revision', async () => {
  const initial = settingsFull().preferences;
  let puts = 0;
  const request = async (path, scope, opts) => {
    if (path === '/preferences') {
      puts++;
      assert.equal(opts.method, 'PUT');
      assert.deepEqual(opts.body, {expected_revision: 'r1', start_hour: 8});
      const next = savedPrefs(initial, opts.body, 'r2');
      return {preferences: next};
    }
    if (path === '/settings') return {profile: 'p', capabilities: {writes: Object.keys(deliverySchemas)}, preferences: initial};
    return api()(path);
  };
  const page = mount(request, null);
  let tree = await page.settle();
  await click(tree, 'Manage');
  tree = await page.settle();
  const start = inputById(tree, 'muse-pref-start-time');
  assert.ok(start, 'start time box is rendered');
  assert.equal(start.props.type, 'time', 'a native clock field: fixed colon, digits per segment');
  assert.equal(start.props.value, '09:00');
  const label = nodes(tree).find(n => n.tag === 'label' && n.props.htmlFor === 'muse-pref-start-time');
  assert.ok(label && /Start time/.test(text(label)), 'every input is labelled');
  assert.equal(text(unsavedBadge(tree) || {children: []}), '');
  assert.equal(buttons(tree).find(b => text(b) === 'Save').props.disabled, true, 'Save disabled until edited');
  changeInput(start, '08:00');
  tree = await page.settle();
  assert.ok(unsavedBadge(tree), 'unsaved badge appears when drafts differ');
  const save = buttons(tree).find(b => text(b) === 'Save');
  assert.equal(save.props.disabled, false);
  assert.equal(buttons(tree).find(b => text(b) === 'Discard').props.disabled, false);
  await click(tree, 'Save');
  tree = await page.settle();
  assert.equal(puts, 1);
  assert.equal(inputById(tree, 'muse-pref-start-time').props.value, '08:00');
  assert.equal(unsavedBadge(tree), undefined, 'drafts clear after Save');
  assert.equal(buttons(tree).find(b => text(b) === 'Save').props.disabled, true);
  assert.equal(alerts(tree).length, 0);
  page.unmount();
});

test('Pacing fields show their labels, save as integers, and reject a bundle of 0', async () => {
  const prefs = settingsFull().preferences, saves = [];
  const request = async (path, scope, opts) => {
    if (path === '/preferences' && opts) { saves.push(opts.body); return {preferences: savedPrefs(prefs, opts.body, 'r2')}; }
    return path === '/settings' ? settingsFull() : {items: [], total: 0, next_cursor: null, complete: true};
  };
  const page = mount(request, null);
  let tree = await page.settle();
  await click(tree, 'Manage');
  tree = await page.settle();
  for (const label of ["Muse's own messages a day", 'Time between messages', 'Notices in one message']) assert.ok(text(tree).includes(label), label);
  changeInput(inputById(tree, 'muse-pref-bundle_max'), '0');
  tree = await page.settle();
  assert.equal(inputById(tree, 'muse-pref-bundle_max').props['aria-invalid'], true);
  changeInput(inputById(tree, 'muse-pref-bundle_max'), '2');
  tree = await page.settle();
  await click(tree, 'Save');
  await page.settle();
  assert.deepEqual(saves, [{expected_revision: 'r1', bundle_max: 2}]);
  page.unmount();
});

test('Topic pause fields show their labels, save as integers, and reject 0 days', async () => {
  const prefs = settingsFull().preferences, saves = [];
  const request = async (path, scope, opts) => {
    if (path === '/preferences' && opts) { saves.push(opts.body); return {preferences: savedPrefs(prefs, opts.body, 'r2')}; }
    return path === '/settings' ? settingsFull() : {items: [], total: 0, next_cursor: null, complete: true};
  };
  const page = mount(request, null);
  let tree = await page.settle();
  await click(tree, 'Manage');
  tree = await page.settle();
  for (const label of ['Rest a topic I keep ignoring', '0 = never pause for this.', 'Days a topic rests']) assert.ok(text(tree).includes(label), label);
  changeInput(inputById(tree, 'muse-pref-topic_pause_days'), '7');
  tree = await page.settle();
  assert.equal(inputById(tree, 'muse-pref-topic_pause_days').props['aria-invalid'], true);
  changeInput(inputById(tree, 'muse-pref-topic_pause_days'), '30');
  changeInput(inputById(tree, 'muse-pref-topic_pause_after'), '0');
  tree = await page.settle();
  await click(tree, 'Save');
  await page.settle();
  assert.deepEqual(saves, [{expected_revision: 'r1', topic_pause_after: 0, topic_pause_days: 30}]);
  page.unmount();
});

test('Blank nullable caps serialize as null, 0 stays 0, and urgent blank is invalid and unsavable', async () => {
  const values = {ordinary_per_day: 5, time_sensitive_per_day: 3, urgent_per_day: 2};
  const prefs = settingsFull({values}).preferences;
  const calls = [];
  let current = prefs, rev = 'r1';
  const request = async (path, scope, opts) => {
    calls.push({path, scope, options: opts});
    if (path === '/settings') return {profile: 'p', capabilities: {writes: Object.keys(deliverySchemas)}, preferences: current};
    if (path === '/preferences') {
      current = savedPrefs(current, opts.body, rev === 'r1' ? 'r2' : 'r3');
      rev = current.revision;
      return {preferences: current};
    }
    return api()(path);
  };
  const page = mount(request, null);
  let tree = await page.settle();
  await click(tree, 'Manage');
  tree = await page.settle();
  const ordinary = inputById(tree, 'muse-pref-ordinary_per_day');
  assert.equal(ordinary.props.value, '5');
  assert.ok(ordinary.props.min === 0 && ordinary.props.max === 50);
  changeInput(ordinary, '');
  tree = await page.settle();
  await click(tree, 'Save');
  tree = await page.settle();
  let put = calls.filter(c => c.path === '/preferences').at(-1);
  assert.deepEqual(put.options.body, {expected_revision: 'r1', ordinary_per_day: null});
  assert.equal(inputById(tree, 'muse-pref-ordinary_per_day').props.value, '');
  changeInput(inputById(tree, 'muse-pref-time_sensitive_per_day'), '0');
  tree = await page.settle();
  await click(tree, 'Save');
  tree = await page.settle();
  put = calls.filter(c => c.path === '/preferences').at(-1);
  assert.deepEqual(put.options.body, {expected_revision: 'r2', time_sensitive_per_day: 0});

  const urgent = inputById(tree, 'muse-pref-urgent_per_day');
  changeInput(urgent, '');
  tree = await page.settle();
  const local = alerts(tree).map(text);
  assert.equal(local.length, 1);
  assert.match(local[0], /Urgent notices a day must be a whole number between 0 and 50/);
  assert.equal(inputById(tree, 'muse-pref-urgent_per_day').props['aria-invalid'], true);
  assert.equal(buttons(tree).find(b => text(b) === 'Save').props.disabled, true, 'blank non-nullable field cannot be saved');
  const before = calls.filter(c => c.path === '/preferences').length;
  await click(tree, 'Discard');
  tree = await page.settle();
  assert.equal(alerts(tree).length, 0);
  assert.equal(inputById(tree, 'muse-pref-urgent_per_day').props.value, '2', 'Discard resets drafts');
  assert.equal(calls.filter(c => c.path === '/preferences').length, before);
  page.unmount();
});

test('Blocked-topic chips trim, ignore empty and duplicates, respect limits, Save the array and Discard resets', async () => {
  const prefs = settingsFull({values: {blocked_topics: ['news']}}).preferences;
  let current = prefs, rev = 'r1';
  const writes = [];
  const request = async (path, scope, opts) => {
    if (path === '/settings') return {profile: 'p', capabilities: {writes: Object.keys(deliverySchemas)}, preferences: current};
    if (path === '/preferences') {
      writes.push(opts.body);
      current = savedPrefs(current, opts.body, rev === 'r1' ? 'r2' : 'r3');
      rev = current.revision;
      return {preferences: current};
    }
    return api()(path);
  };
  const page = mount(request, null);
  let tree = await page.settle();
  await click(tree, 'Manage');
  tree = await page.settle();
  assert.deepEqual(topicChips(tree), ['news']);
  assert.equal(buttons(tree).find(b => b.props['aria-label'] === 'Remove topic news').props.type, 'button');
  const addInput = inputById(tree, 'muse-pref-blocked_topics-input');
  assert.equal(addInput.props.type, 'text');
  assert.equal(addInput.props.maxLength, 100);
  assert.ok(nodes(tree).some(n => n.tag === 'label' && n.props.htmlFor === 'muse-pref-blocked_topics-input'), 'add input labelled');
  changeInput(addInput, '  sports  ');
  tree = await page.settle();
  await click(tree, 'Add');
  tree = await page.settle();
  assert.deepEqual(topicChips(tree), ['news', 'sports']);
  assert.equal(inputById(tree, 'muse-pref-blocked_topics-input').props.value, '');
  changeInput(inputById(tree, 'muse-pref-blocked_topics-input'), 'news');
  tree = await page.settle();
  await click(tree, 'Add');
  tree = await page.settle();
  assert.deepEqual(topicChips(tree), ['news', 'sports'], 'duplicate ignored');
  changeInput(inputById(tree, 'muse-pref-blocked_topics-input'), '   ');
  tree = await page.settle();
  await click(tree, 'Add');
  tree = await page.settle();
  assert.deepEqual(topicChips(tree), ['news', 'sports'], 'blank ignored');
  changeInput(inputById(tree, 'muse-pref-blocked_topics-input'), 'x'.repeat(101));
  tree = await page.settle();
  await click(tree, 'Add');
  tree = await page.settle();
  assert.deepEqual(topicChips(tree), ['news', 'sports'], 'over-long topic ignored');
  await click(tree, 'Save');
  tree = await page.settle();
  assert.deepEqual(writes, [{expected_revision: 'r1', blocked_topics: ['news', 'sports']}]);
  assert.equal(unsavedBadge(tree), undefined);
  tree = await page.settle();
  buttons(tree).find(b => b.props['aria-label'] === 'Remove topic news').props.onClick();
  tree = await page.settle();
  assert.deepEqual(topicChips(tree), ['sports']);
  assert.ok(unsavedBadge(tree));
  await click(tree, 'Discard');
  tree = await page.settle();
  assert.deepEqual(topicChips(tree), ['news', 'sports'], 'Discard restores saved chips');
  assert.equal(unsavedBadge(tree), undefined);
  page.unmount();

  // Limits come from the server schema: 2 items max, 5 characters each.
  const smallFields = {...deliverySchemas, blocked_topics: {type: 'array', items: {type: 'string', maxLength: 5}, maxItems: 2}};
  const small = settingsFull({values: {blocked_topics: ['one', 'two']}, fields: smallFields}).preferences;
  const smallPage = mount(async path => path === '/settings'
    ? {profile: 'p', capabilities: {writes: Object.keys(deliverySchemas)}, preferences: small} : api()(path), null);
  let smallTree = await smallPage.settle();
  await click(smallTree, 'Manage');
  smallTree = await smallPage.settle();
  assert.equal(inputById(smallTree, 'muse-pref-blocked_topics-input').props.maxLength, 5);
  const add = buttons(smallTree).find(b => text(b) === 'Add');
  assert.equal(add.props.disabled, true, 'Add disabled at maxItems');
  assert.equal(buttons(smallTree).find(b => b.props['aria-label'] === 'Remove topic one').props.disabled, false);
  await buttons(smallTree).find(b => b.props['aria-label'] === 'Remove topic one').props.onClick();
  smallTree = await smallPage.settle();
  const addAfter = buttons(smallTree).find(b => text(b) === 'Add');
  assert.equal(addAfter.props.disabled, false, 'Add enabled after removing a chip');
  smallPage.unmount();
});

test('A 409 conflict on delivery Save shows Changed elsewhere, disables controls, and Reload clears drafts', async () => {
  const initial = settingsFull({values: {start_hour: 9}}).preferences;
  let gets = 0, server = initial;
  const request = async (path, scope, opts) => {
    if (path === '/settings') {
      gets++;
      return {profile: 'p', capabilities: {writes: Object.keys(deliverySchemas)}, preferences: server};
    }
    if (path === '/preferences') {
      const err = new Error('Conflict');
      err.status = 409;
      err.detail = {code: 'revision_conflict', message: 'stale revision', current_revision: 'r2'};
      throw err;
    }
    return api()(path);
  };
  const page = mount(request, null);
  let tree = await page.settle();
  await click(tree, 'Manage');
  tree = await page.settle();
  changeInput(inputById(tree, 'muse-pref-start-time'), '07:00');
  tree = await page.settle();
  await click(tree, 'Save');
  tree = await page.settle();
  const shown = alerts(tree).map(text);
  assert.equal(shown.length, 1);
  assert.match(shown[0], /Changed elsewhere — Reload/);
  assert.equal(inputById(tree, 'muse-pref-start-time').props.disabled, true);
  assert.equal(inputById(tree, 'muse-pref-blocked_topics-input').props.disabled, true);
  assert.equal(buttons(tree).find(b => text(b) === 'Save').props.disabled, true);
  assert.equal(buttons(tree).find(b => text(b) === 'Discard').props.disabled, true);
  assert.equal(switchInput(tree).props.disabled, true, 'the shared Daily brief switch is disabled while stale');
  server = settingsFull({values: {start_hour: 8}, revision: 'r2'}).preferences;
  await click(tree, 'Reload');
  tree = await page.settle();
  assert.equal(gets, 2);
  assert.equal(alerts(tree).length, 0);
  assert.equal(inputById(tree, 'muse-pref-start-time').props.value, '08:00');
  assert.equal(inputById(tree, 'muse-pref-start-time').props.disabled, false);
  assert.equal(unsavedBadge(tree), undefined, 'Reload clears the draft');
  assert.equal(switchInput(tree).props.disabled, false);
  page.unmount();
});

test('Exact-time reminders switch saves alone, defaults on and leaves delivery drafts alone', async () => {
  const initial = settingsFull({values: {timed_reminders_quiet_hours: false}}).preferences;
  const puts = [];
  const request = async (path, scope, opts) => {
    if (path === '/settings') return {profile: 'p', capabilities: {writes: Object.keys(deliverySchemas)}, preferences: initial};
    if (path === '/preferences') { puts.push(opts); return {preferences: savedPrefs(initial, opts.body, 'r2')}; }
    return api()(path);
  };
  const page = mount(request, null);
  let tree = await page.settle();
  await click(tree, 'Manage');
  tree = await page.settle();
  assert.equal(inputById(tree, 'muse-pref-timed_reminders_quiet_hours'), undefined, 'not a number field');
  const box = inputById(tree, 'muse-timed-reminders');
  assert.equal(box.props.checked, false);
  assert.ok(nodes(tree).some(n => text(n) === 'When off, reminders wait until your waking hours start.'));
  changeInput(inputById(tree, 'muse-pref-end-time'), '21:00');
  tree = await page.settle();
  inputById(tree, 'muse-timed-reminders').props.onChange({target: {checked: true}});
  tree = await page.settle();
  assert.deepEqual(puts[0].body, {expected_revision: 'r1', timed_reminders_quiet_hours: true});
  assert.equal(inputById(tree, 'muse-timed-reminders').props.checked, true);
  assert.equal(inputById(tree, 'muse-pref-end-time').props.value, '21:00', 'an unsaved delivery draft survives');
  page.unmount();
});

test('Double-clicking Save while pending issues one PUT and disables both controls and the Daily brief switch', async () => {
  const initial = settingsFull({values: {end_hour: 22}}).preferences;
  const puts = [];
  let release;
  const request = async (path, scope, opts) => {
    if (path === '/settings') return {profile: 'p', capabilities: {writes: Object.keys(deliverySchemas)}, preferences: initial};
    if (path === '/preferences') {
      puts.push(opts);
      return new Promise(resolve => {
        release = () => resolve({preferences: savedPrefs(initial, opts.body, 'r2')});
      });
    }
    return api()(path);
  };
  const page = mount(request, null);
  let tree = await page.settle();
  await click(tree, 'Manage');
  tree = await page.settle();
  changeInput(inputById(tree, 'muse-pref-end-time'), '21:00');
  tree = await page.settle();
  const save = buttons(tree).find(b => text(b) === 'Save');
  save.props.onClick({});
  save.props.onClick({});
  tree = await page.settle();
  assert.equal(puts.length, 1, 'double click while pending issues one PUT');
  assert.deepEqual(puts[0].body, {expected_revision: 'r1', end_hour: 21});
  assert.equal(manageCard(tree).props['aria-busy'], true);
  assert.equal(inputById(tree, 'muse-pref-end-time').props.disabled, true);
  assert.equal(buttons(tree).find(b => text(b) === 'Save').props.disabled, true);
  assert.equal(buttons(tree).find(b => text(b) === 'Discard').props.disabled, true);
  assert.equal(switchInput(tree).props.disabled, true);
  release();
  await flush();
  tree = await page.settle();
  assert.equal(manageCard(tree).props['aria-busy'], undefined);
  assert.equal(inputById(tree, 'muse-pref-end-time').props.value, '21:00');
  assert.equal(inputById(tree, 'muse-pref-end-time').props.disabled, false);
  assert.equal(unsavedBadge(tree), undefined);
  assert.equal(switchInput(tree).props.disabled, false);
  page.unmount();
});

test('Changing profile clears delivery drafts and ignores a late save response from the old profile', async () => {
  const pPrefs = settingsFull({values: {start_hour: 9}, revision: 'p1'}).preferences;
  const qPrefs = settingsFull({values: {start_hour: 7}, revision: 'q1'}).preferences;
  const scope = {key: 'host:p', profile: 'p', connection: 'local', label: 'Local · p', current: () => true};
  let releasePut, puts = 0;
  const request = async (path, s, opts) => {
    if (path === '/settings') return {profile: s.profile, capabilities: {writes: Object.keys(deliverySchemas)},
      preferences: s.profile === 'q' ? qPrefs : pPrefs};
    if (path === '/preferences') {
      puts++;
      return new Promise(resolve => { releasePut = () => resolve({preferences: savedPrefs(pPrefs, opts.body, 'p2')}); });
    }
    return api()(path);
  };
  const page = mount(request, null, scope);
  let tree = await page.settle();
  await click(tree, 'Manage');
  tree = await page.settle();
  changeInput(inputById(tree, 'muse-pref-start-time'), '05:00');
  tree = await page.settle();
  assert.ok(unsavedBadge(tree));
  await click(tree, 'Save');
  tree = await page.settle();
  assert.equal(puts, 1);
  scope.key = 'host:q'; scope.profile = 'q';
  page.rerender();
  tree = await page.settle();
  assert.equal(inputById(tree, 'muse-pref-start-time').props.value, '07:00', 'new profile loads its own settings');
  assert.equal(unsavedBadge(tree), undefined, 'drafts cleared on profile change');
  assert.equal(buttons(tree).find(b => text(b) === 'Save').props.disabled, true);
  releasePut();
  await flush();
  tree = await page.settle();
  assert.equal(inputById(tree, 'muse-pref-start-time').props.value, '07:00', 'late response from the old profile is ignored');
  assert.equal(unsavedBadge(tree), undefined);
  page.unmount();
});

test('Delivery fields absent from writes or schemas hide their controls', async () => {
  const partial = settingsFull({writes: ['brief', 'start_hour'], fields: deliverySchemas});
  let page = mount(async path => path === '/settings' ? partial : api()(path), null);
  let tree = await page.settle();
  await click(tree, 'Manage');
  tree = await page.settle();
  assert.ok(inputById(tree, 'muse-pref-start-time'), 'the one written field renders');
  assert.equal(nodes(tree).filter(n => n.tag === 'input' && /^muse-pref-/.test(n.props.id || '')).length, 1, 'only the start time box');
  assert.equal(inputById(tree, 'muse-pref-end-time'), undefined);
  assert.equal(inputById(tree, 'muse-pref-blocked_topics-input'), undefined);
  page.unmount();

  const noSchemas = settingsFull({writes: Object.keys(deliverySchemas), fields: ['brief']});
  page = mount(async path => path === '/settings' ? noSchemas : api()(path), null);
  tree = await page.settle();
  await click(tree, 'Manage');
  tree = await page.settle();
  assert.ok(switchInput(tree), 'Daily brief still renders');
  assert.ok(!text(tree).includes('Proactive delivery'));
  assert.equal(nodes(tree).filter(n => n.tag === 'input' && n.props.type === 'number').length, 0);
  page.unmount();
});

test('Dirty delivery drafts survive a Daily brief save and share the advanced revision', async () => {
  const initial = settingsFull({values: {start_hour: 9, brief: false}, revision: 'r1'}).preferences;
  let current = initial;
  const puts = [];
  const request = async (path, scope, opts) => {
    if (path === '/settings') return {profile: 'p', capabilities: {writes: Object.keys(deliverySchemas)}, preferences: current};
    if (path === '/preferences') {
      puts.push(opts.body);
      current = savedPrefs(current, opts.body, 'r' + (puts.length + 1));
      return {preferences: current};
    }
    return api()(path);
  };
  const page = mount(request, null);
  let tree = await page.settle();
  await click(tree, 'Manage');
  tree = await page.settle();
  changeInput(inputById(tree, 'muse-pref-start-time'), '08:00');
  tree = await page.settle();
  assert.ok(unsavedBadge(tree));
  await switchInput(tree).props.onChange({target: {checked: true}});
  tree = await page.settle();
  assert.deepEqual(puts, [{expected_revision: 'r1', brief: true}]);
  assert.equal(switchInput(tree).props.checked, true);
  assert.equal(inputById(tree, 'muse-pref-start-time').props.value, '08:00', 'draft survives the brief save');
  assert.ok(unsavedBadge(tree), 'draft still unsaved');
  await click(tree, 'Save');
  tree = await page.settle();
  assert.equal(puts.length, 2);
  assert.deepEqual(puts[1], {expected_revision: 'r2', start_hour: 8}, 'later delivery Save uses the advanced revision and only its changed field');
  assert.equal(unsavedBadge(tree), undefined);
  assert.equal(inputById(tree, 'muse-pref-start-time').props.value, '08:00');
  assert.equal(switchInput(tree).props.checked, true);
  page.unmount();
});

test('Editing after a failed delivery save drops Retry and the next Save sends the current value', async () => {
  const initial = settingsFull({values: {start_hour: 9}, revision: 'r1'}).preferences;
  const puts = [];
  let fail = true;
  const request = async (path, scope, opts) => {
    if (path === '/settings') return {profile: 'p', capabilities: {writes: Object.keys(deliverySchemas)}, preferences: initial};
    if (path === '/preferences') {
      puts.push(opts.body);
      if (fail) {
        const err = new Error('HTTP 500');
        err.status = 500;
        err.detail = {message: 'Disk full'};
        throw err;
      }
      return {preferences: savedPrefs(initial, opts.body, 'r2')};
    }
    return api()(path);
  };
  const page = mount(request, null);
  let tree = await page.settle();
  await click(tree, 'Manage');
  tree = await page.settle();
  changeInput(inputById(tree, 'muse-pref-start-time'), '08:00');
  tree = await page.settle();
  await click(tree, 'Save');
  tree = await page.settle();
  assert.deepEqual(puts, [{expected_revision: 'r1', start_hour: 8}]);
  assert.equal(alerts(tree).length, 1);
  assert.ok(buttons(alerts(tree)[0]).some(b => text(b) === 'Retry'));
  changeInput(inputById(tree, 'muse-pref-start-time'), '07:00');
  tree = await page.settle();
  assert.equal(alerts(tree).length, 0, 'editing a draft clears the failed delivery Retry');
  assert.ok(unsavedBadge(tree));
  fail = false;
  await click(tree, 'Save');
  tree = await page.settle();
  assert.deepEqual(puts, [{expected_revision: 'r1', start_hour: 8}, {expected_revision: 'r1', start_hour: 7}]);
  assert.equal(inputById(tree, 'muse-pref-start-time').props.value, '07:00');
  assert.equal(alerts(tree).length, 0);
  page.unmount();
});

test('Editing or discarding delivery drafts leaves a failed Daily brief toggle Retry intact', async () => {
  const initial = settingsFull({values: {start_hour: 9, brief: false}, revision: 'r1'}).preferences;
  const puts = [];
  const request = async (path, scope, opts) => {
    if (path === '/settings') return {profile: 'p', capabilities: {writes: Object.keys(deliverySchemas)}, preferences: initial};
    if (path === '/preferences') {
      puts.push(opts.body);
      const err = new Error('HTTP 500');
      err.status = 500;
      err.detail = {message: 'Disk full'};
      throw err;
    }
    return api()(path);
  };
  const page = mount(request, null);
  let tree = await page.settle();
  await click(tree, 'Manage');
  tree = await page.settle();
  await switchInput(tree).props.onChange({target: {checked: true}});
  tree = await page.settle();
  assert.deepEqual(puts, [{expected_revision: 'r1', brief: true}]);
  assert.match(alerts(tree).map(text)[0], /Disk full/);
  changeInput(inputById(tree, 'muse-pref-start-time'), '08:00');
  tree = await page.settle();
  assert.equal(alerts(tree).length, 1, 'delivery draft edit keeps the brief Retry');
  assert.ok(buttons(alerts(tree)[0]).some(b => text(b) === 'Retry'));
  await click(tree, 'Discard');
  tree = await page.settle();
  assert.equal(inputById(tree, 'muse-pref-start-time').props.value, '09:00');
  assert.equal(alerts(tree).length, 1, 'Discard keeps the brief Retry');
  await click(tree, 'Retry');
  tree = await page.settle();
  assert.equal(puts.length, 2);
  assert.deepEqual(puts[1], {expected_revision: 'r1', brief: true});
  page.unmount();
});

test('both hosts are built from this page: Dashboard passes no draft, Desktop drafts only through museComposerDraft', () => {
  const dist = read('../dashboard/dist/index.js'), desktop = read('../desktop/plugin.js');
  assert.ok(dist.includes(source) && desktop.includes(source), 'run python ui/build.py');
  assert.ok(dist.includes('makeMusePage(React,useScope,request,null,profileAdmin,download)'));
  assert.match(desktop, /typeof host\.composer\?\.insertText==='function'[^]*museComposerDraft\(host,text,scope\)/);
  assert.deepEqual(source.match(/\bdraft\(/g), ['draft('], 'buttons go through compose(), never the host draft directly');
  assert.ok(source.includes('await draft(text, scope)'));

  const dashRead = dist.split('\n').find(line => line.includes("SDK.fetchJSON('/api/plugins/hermes-muse'+path") && line.includes("'profile=default&selected_profile='"));
  assert.ok(dashRead, 'dashboard read wrapper keeps profile=default&selected_profile');
  const dashWrite = dist.split('\n').find(line => line.includes("profile='+encodeURIComponent(scope.profile)") && line.includes('options.method'));
  assert.ok(dashWrite, 'dashboard write wrapper targets the selected profile');
  assert.ok(!dashWrite.includes('selected_profile'), 'dashboard writes never append selected_profile');
  assert.ok(dashWrite.includes('{method:options.method'));
  assert.ok(dashWrite.includes("headers:{'Content-Type':'application/json'}"));
  assert.ok(dashWrite.includes('body:JSON.stringify(options.body)'));

  assert.match(desktop, /async function request\(path,scope,options\) \{\n   if \(!scope\.current\(\)\) throw new Error\('Connection changed; refresh Muse'\);/);
  assert.ok(desktop.split('\n').some(line => line.includes("return ctx.rest(path+(path.includes('?')?'&':'?')+'profile='+encodeURIComponent(scope.profile), options);")),
    'desktop writes forward options to ctx.rest');
  assert.ok(desktop.includes("return ctx.rest(path+(path.includes('?')?'&':'?')+'profile='+encodeURIComponent(scope.profile));"),
    'desktop reads are unchanged');
});

test('Recent notices list rows with category/state/kind/priority/time, rateable buttons with aria-pressed rating, and read-only code rows', async () => {
  const model = {id: 'notice-1', state: 'sent', kind: 'tell', priority: 'ordinary', topic: 'news', category: 'patrol',
    rateable: true, rating: 'useful', sent_at: 1700000000, title: 'Server disk is almost full', text: 'The disk on prod-1 is at 92%.'};
  const code = {id: 'notice-2', state: 'sent', kind: 'tell', priority: 'urgent', topic: 'muse-health', category: 'health',
    rateable: false, rating: null, sent_at: 1699990000, title: 'Health check', text: 'A health item needs attention.'};
  const request = async path => {
    if (path === '/settings') return settingsWrites(['preferences']);
    if (path.startsWith('/notices')) return {items: [model, code], total: 2, next_cursor: null, complete: true};
    if (path.startsWith('/commitments')) return {items: [], total: 0, next_cursor: null, complete: true};
    return api()(path);
  };
  const page = mount(request, null);
  let tree = await page.settle();
  await click(tree, 'Manage');
  tree = await page.settle();
  const card = manageCardByLabel(tree, 'Recent notices');
  assert.ok(card);
  assert.equal(card.props['aria-busy'], undefined);
  const shown = text(card);
  for (const part of ['Server disk is almost full', 'The disk on prod-1 is at 92%.', 'patrol', 'sent', 'tell',
    'ordinary', 'Health check', 'A health item needs attention.', 'health', 'urgent']) assert.ok(shown.includes(part), part);
  assert.match(shown, /[A-Z][a-z]{2} \d+ \d\d:\d\d/, 'sent time is formatted');
  const modelRow = rowWith(tree, 'Recent notices', 'Server disk is almost full');
  assert.ok(modelRow && !text(modelRow).includes('Health check'));
  const mButtons = buttons(modelRow);
  assert.deepEqual(mButtons.map(text), ['Useful', 'Not useful', 'Stop']);
  assert.equal(mButtons[0].props['aria-pressed'], true, 'current useful rating marked');
  assert.equal(mButtons[1].props['aria-pressed'], false);
  assert.equal(mButtons[2].props['aria-pressed'], false);
  const codeRow = rowWith(tree, 'Recent notices', 'Health check');
  assert.ok(codeRow);
  assert.equal(buttons(codeRow).length, 0, 'code-category rows are read-only');
  page.unmount();
});

test('Notice feedback POSTs the value, disables the row while pending, updates the rating, and Stop is an inline two-step confirm with focus', async () => {
  const model = {id: 'notice-1', state: 'sent', kind: 'tell', priority: 'ordinary', topic: 'news', category: 'patrol',
    rateable: true, rating: null, sent_at: 1700000000, title: 'Server disk is almost full', text: 'The disk on prod-1 is at 92%.'};
  const calls = [];
  const held = deferred();
  let hold = true;
  const request = async (path, scope, options) => {
    calls.push({path, options});
    if (path === '/settings') return settingsWrites(['preferences']);
    if (path.startsWith('/notices') && path.includes('feedback')) {
      if (hold) { hold = false; return held.promise; }
      return {result: 'recorded', id: model.id, value: options.body.value};
    }
    if (path.startsWith('/notices')) return {items: [model], total: 1, next_cursor: null, complete: true};
    if (path.startsWith('/commitments')) return {items: [], total: 0, next_cursor: null, complete: true};
    return api()(path);
  };
  const page = mount(request, null);
  let tree = await page.settle();
  await click(tree, 'Manage');
  tree = await page.settle();
  const row = () => rowWith(tree, 'Recent notices', 'Server disk is almost full');
  assert.equal(buttonIn(row(), 'Useful').props['aria-pressed'], false);
  const useful = buttonIn(row(), 'Useful');
  useful.props.onClick({});
  useful.props.onClick({});
  tree = await page.settle();
  let posts = calls.filter(c => c.path.includes('/feedback'));
  assert.equal(posts.length, 1, 'double click while pending issues one POST');
  assert.equal(posts[0].path, '/notices/notice-1/feedback');
  assert.deepEqual(posts[0].options, {method: 'POST', body: {value: 'useful'}});
  assert.equal(buttonIn(row(), 'Useful').props.disabled, true, 'pending row buttons disabled');
  assert.equal(buttonIn(row(), 'Stop').props.disabled, true);
  assert.equal(manageCardByLabel(tree, 'Recent notices').props['aria-busy'], true);
  held.resolve({result: 'recorded', id: model.id, value: 'useful'});
  await flush();
  tree = await page.settle();
  assert.equal(buttonIn(row(), 'Useful').props['aria-pressed'], true);
  assert.equal(buttonIn(row(), 'Useful').props.disabled, false);
  assert.equal(manageCardByLabel(tree, 'Recent notices').props['aria-busy'], undefined);

  const before = calls.filter(c => c.path.includes('/feedback')).length;
  await click(row(), 'Stop');
  tree = await page.settle();
  assert.equal(calls.filter(c => c.path.includes('/feedback')).length, before, 'Stop opens a confirm without POSTing');
  const confirmOf = () => nodes(manageCardByLabel(tree, 'Recent notices')).find(n => n.props['aria-label'] === 'Confirm stopping similar notices');
  let confirm = confirmOf();
  assert.ok(confirm);
  assert.match(text(confirm), /Stop quiets similar new notices.*cannot recall a notice that was already sent/);
  let focused = false;
  buttonIn(confirm, 'Confirm stop').props.ref({focus: () => { focused = true; }});
  assert.equal(focused, true, 'focus moves to the inline confirm');
  await click(confirm, 'Cancel');
  tree = await page.settle();
  confirm = confirmOf();
  assert.equal(confirm, undefined, 'Cancel closes the confirm');
  assert.equal(calls.filter(c => c.path.includes('/feedback')).length, before, 'Cancel sends nothing');
  await click(row(), 'Stop');
  tree = await page.settle();
  confirm = confirmOf();
  await click(confirm, 'Confirm stop');
  tree = await page.settle();
  posts = calls.filter(c => c.path.includes('/feedback'));
  assert.equal(posts.length, before + 1);
  assert.deepEqual(posts.at(-1).options, {method: 'POST', body: {value: 'stop'}});
  assert.equal(confirmOf(), undefined);
  assert.equal(buttonIn(row(), 'Stop').props['aria-pressed'], true);
  page.unmount();
});

test('Commitments show what/kind/due/state; Done and Drop POST close with pending disable and leave the open list; finished toggle uses state=all', async () => {
  const open1 = {id: 'commit-1', what: 'Pay the rent', kind: 'reminder', state: 'open', due_at: 1700003600, created: 1699900000, reminded_at: null};
  const open2 = {id: 'commit-2', what: 'Follow up with Sam', kind: 'commitment', state: 'open', due_at: null, created: 1699900100, reminded_at: null};
  const done = {id: 'commit-3', what: 'Send the invoice', kind: 'commitment', state: 'done', due_at: 1699990000, created: 1699800000, reminded_at: null};
  const calls = [];
  let pendingClose = null;
  const request = async (path, scope, options) => {
    calls.push({path, options});
    if (path === '/settings') return settingsWrites(['preferences']);
    if (path.startsWith('/notices')) return {items: [], total: 0, next_cursor: null, complete: true};
    if (path.startsWith('/commitments') && options) {
      if (pendingClose) return pendingClose.promise;
      return {result: 'closed', id: decodeURIComponent(path.split('/')[2]), state: options.body.state};
    }
    if (path.startsWith('/commitments')) {
      const params = new URLSearchParams(path.split('?')[1]);
      return params.get('state') === 'all'
        ? {items: [open1, open2, done], total: 3, next_cursor: null, complete: true}
        : {items: [open1, open2], total: 2, next_cursor: null, complete: true};
    }
    return api()(path);
  };
  const page = mount(request, null);
  let tree = await page.settle();
  tree = await goTo(page, 'Commitments');
  const card = () => manageCardByLabel(tree, 'Commitments');
  assert.ok(card());
  const firstText = text(rowWith(tree, 'Commitments', 'Pay the rent'));
  for (const part of ['Pay the rent', 'reminder', 'Due', 'open']) assert.ok(firstText.includes(part), part);
  assert.match(firstText, /Due [A-Z][a-z]{2} \d+ \d\d:\d\d/);
  assert.ok(text(rowWith(tree, 'Commitments', 'Follow up with Sam')).includes('No due date'));

  pendingClose = deferred();
  const doneBtn = buttonIn(rowWith(tree, 'Commitments', 'Pay the rent'), 'Done');
  doneBtn.props.onClick({});
  doneBtn.props.onClick({});
  tree = await page.settle();
  let posts = calls.filter(c => c.options && c.options.method === 'POST');
  assert.equal(posts.length, 1, 'double click while pending issues one POST');
  assert.equal(posts[0].path, '/commitments/commit-1/close');
  assert.deepEqual(posts[0].options, {method: 'POST', body: {state: 'done'}});
  assert.equal(buttonIn(rowWith(tree, 'Commitments', 'Pay the rent'), 'Drop').props.disabled, true, 'pending row buttons disabled');
  assert.equal(buttonIn(rowWith(tree, 'Commitments', 'Follow up with Sam'), 'Done').props.disabled, true, 'card action buttons disabled while pending');
  assert.equal(card().props['aria-busy'], true);
  pendingClose.resolve({result: 'closed', id: 'commit-1', state: 'done'});
  pendingClose = null;
  await flush();
  tree = await page.settle();
  assert.equal(rowWith(tree, 'Commitments', 'Pay the rent'), undefined, 'closed row leaves the open list');
  assert.equal(card().props['aria-busy'], undefined);

  await click(rowWith(tree, 'Commitments', 'Follow up with Sam'), 'Drop');
  tree = await page.settle();
  posts = calls.filter(c => c.options && c.options.method === 'POST');
  assert.equal(posts.length, 2);
  assert.equal(posts[1].path, '/commitments/commit-2/close');
  assert.deepEqual(posts[1].options.body, {state: 'dropped'});
  assert.equal(rowWith(tree, 'Commitments', 'Follow up with Sam'), undefined);

  await click(card(), 'Show finished');
  tree = await page.settle();
  assert.equal(calls.filter(c => c.path.startsWith('/commitments') && !c.options).at(-1).path,
    '/commitments?limit=25&state=all');
  const doneRow = rowWith(tree, 'Commitments', 'Send the invoice');
  assert.ok(doneRow);
  assert.ok(text(doneRow).includes('done'));
  assert.equal(buttonIn(doneRow, 'Done'), undefined, 'terminal rows have no Done/Drop');
  assert.equal(buttonIn(doneRow, 'Drop'), undefined);
  assert.ok(buttonIn(doneRow, 'Forget'));
  const openRowAll = rowWith(tree, 'Commitments', 'Pay the rent');
  await click(openRowAll, 'Done');
  tree = await page.settle();
  const closedRowAll = rowWith(tree, 'Commitments', 'Pay the rent');
  assert.ok(closedRowAll, 'finished view keeps the row and updates its state');
  assert.ok(text(closedRowAll).includes('done'));
  assert.equal(buttonIn(closedRowAll, 'Done'), undefined);
  assert.ok(buttonIn(closedRowAll, 'Forget'));
  page.unmount();
});

test('Commitment Forget is an inline two-step confirm with focus/cancel and POSTs with no body', async () => {
  const open = {id: 'commit-1', what: 'Pay the rent', kind: 'reminder', state: 'open', due_at: 1700003600, created: 1699900000, reminded_at: null};
  const calls = [];
  let pendingForget = null, hold = false;
  const request = async (path, scope, options) => {
    calls.push({path, options});
    if (path === '/settings') return settingsWrites(['preferences']);
    if (path.startsWith('/notices')) return {items: [], total: 0, next_cursor: null, complete: true};
    if (path.startsWith('/commitments')) {
      if (options) {
        if (hold) { hold = false; return pendingForget.promise; }
        return {result: 'forgotten', id: 'commit-1'};
      }
      return {items: [open], total: 1, next_cursor: null, complete: true};
    }
    return api()(path);
  };
  const page = mount(request, null);
  let tree = await page.settle();
  tree = await goTo(page, 'Commitments');
  const card = () => manageCardByLabel(tree, 'Commitments');
  const confirmOf = () => nodes(card()).find(n => n.props['aria-label'] === 'Confirm forgetting this commitment');
  await click(rowWith(tree, 'Commitments', 'Pay the rent'), 'Forget');
  tree = await page.settle();
  assert.equal(calls.filter(c => c.options && c.options.method === 'POST').length, 0, 'Forget opens a confirm without POSTing');
  let confirm = confirmOf();
  assert.ok(confirm);
  assert.match(text(confirm), /Forget scrubs this commitment.*tombstone.*Sent reminders stay in your chat/);
  let focused = false;
  buttonIn(confirm, 'Confirm forget').props.ref({focus: () => { focused = true; }});
  assert.equal(focused, true, 'focus moves to the inline confirm');
  await click(confirm, 'Cancel');
  tree = await page.settle();
  assert.equal(confirmOf(), undefined);
  assert.equal(calls.filter(c => c.options && c.options.method === 'POST').length, 0);
  await click(rowWith(tree, 'Commitments', 'Pay the rent'), 'Forget');
  tree = await page.settle();
  confirm = confirmOf();
  pendingForget = deferred(); hold = true;
  click(confirm, 'Confirm forget');
  tree = await page.settle();
  const posts = calls.filter(c => c.options && c.options.method === 'POST');
  assert.equal(posts.length, 1);
  assert.equal(posts[0].path, '/commitments/commit-1/forget');
  assert.deepEqual(posts[0].options, {method: 'POST'}, 'forget sends an empty body, not {}');
  assert.equal(posts[0].options.body, undefined);
  assert.equal(card().props['aria-busy'], true);
  pendingForget.resolve({result: 'forgotten', id: 'commit-1'});
  await flush();
  tree = await page.settle();
  assert.equal(rowWith(tree, 'Commitments', 'Pay the rent'), undefined);
  assert.equal(card().props['aria-busy'], undefined);
  page.unmount();
});

test('Reset learning asks inline confirm with focus/cancel, POSTs an empty body, disables while pending and reports the result', async () => {
  const held = deferred();
  let hold = true, posts = 0, lastOptions;
  const request = async (path, scope, options) => {
    if (path === '/settings') return settingsWrites(['preferences']);
    if (path === '/learning/reset') {
      posts++; lastOptions = options;
      if (hold) { hold = false; return held.promise; }
      return {ok: true, result: 'reset'};
    }
    if (path.startsWith('/notices')) return {items: [], total: 0, next_cursor: null, complete: true};
    if (path.startsWith('/commitments')) return {items: [], total: 0, next_cursor: null, complete: true};
    return api()(path);
  };
  const page = mount(request, null);
  let tree = await page.settle();
  await click(tree, 'Manage');
  tree = await page.settle();
  const card = () => manageCardByLabel(tree, 'Learned quieting');
  assert.ok(card());
  assert.match(text(card()), /ratings-driven quieting/i);
  const confirmOf = () => nodes(card()).find(n => n.props['aria-label'] === 'Confirm resetting learned quieting');
  await click(card(), 'Reset learning');
  tree = await page.settle();
  let confirm = confirmOf();
  assert.ok(confirm);
  let focused = false;
  buttonIn(confirm, 'Confirm reset').props.ref({focus: () => { focused = true; }});
  assert.equal(focused, true, 'focus moves to the inline confirm');
  await click(confirm, 'Cancel');
  tree = await page.settle();
  assert.equal(confirmOf(), undefined);
  assert.equal(posts, 0, 'Cancel sends nothing');
  await click(card(), 'Reset learning');
  tree = await page.settle();
  confirm = confirmOf();
  click(confirm, 'Confirm reset');
  tree = await page.settle();
  assert.equal(posts, 1);
  assert.deepEqual(lastOptions, {method: 'POST'}, 'reset sends an empty body, not {}');
  assert.equal(lastOptions.body, undefined);
  assert.equal(card().props['aria-busy'], true);
  assert.equal(buttonIn(confirmOf(), 'Confirm reset').props.disabled, true);
  held.resolve({ok: true, result: 'reset'});
  await flush();
  tree = await page.settle();
  assert.equal(card().props['aria-busy'], undefined);
  assert.ok(nodes(card()).some(n => n.props.role === 'status' && text(n) === 'Learned quieting reset.'));
  assert.equal(alerts(tree).length, 0);
  page.unmount();
});

test('Check in now: shows the status read on entry, POSTs an empty body once while pending, reports requested, held and failed states, and is gated by the write capability', async () => {
  const held = deferred();
  let posts = 0, lastOptions, status = {state: 'idle'}, fail = false;
  const request = async (path, scope, options) => {
    if (path === '/settings') return settingsWrites(['checkin']);
    if (path === '/checkin' && options && options.method === 'POST') {
      posts++; lastOptions = options;
      if (fail) throw Object.assign(new Error('the check-in job is paused; resume muse-daily-checkin first'), {status: 409});
      return held.promise;
    }
    if (path === '/checkin/status') return status;
    if (path.startsWith('/notices')) return {items: [], total: 0, next_cursor: null, complete: true};
    if (path.startsWith('/commitments')) return {items: [], total: 0, next_cursor: null, complete: true};
    return api()(path);
  };
  const page = mount(request, null);
  let tree = await page.settle();
  await click(tree, 'Manage');
  tree = await page.settle();
  const card = () => manageCardByLabel(tree, 'Brief me now');
  assert.ok(card(), 'the card shows with the checkin write capability');
  assert.equal(nodes(card()).some(n => n.props.role === 'status'), false, 'idle shows no status line');
  click(card(), 'Brief me now');
  click(card(), 'Brief me now');
  tree = await page.settle();
  assert.equal(posts, 1, 'a second click while pending sends nothing');
  assert.deepEqual(lastOptions, {method: 'POST'}, 'an empty body, not {}');
  assert.equal(card().props['aria-busy'], true);
  assert.equal(buttonIn(card(), 'Brief me now').props.disabled, true);
  held.resolve({ok: true, result: 'requested', status: {state: 'requested'}});
  await flush();
  tree = await page.settle();
  assert.equal(card().props['aria-busy'], undefined);
  assert.match(text(nodes(card()).find(n => n.props.role === 'status')), /on its way/);
  page.unmount();

  for (const [shown, expected] of [
    [{state: 'done', notice: {id: 'n', state: 'scheduled', reason: 'schedule', until: 4102444800}}, /held \(schedule\) until/],
    [{state: 'done', notice: {id: 'n', state: 'withdrawn', reason: 'topic_blocked'}}, /not delivered: topic_blocked/],
    [{state: 'done', notice: {id: 'n', state: 'sent', reason: 'receipt:sent:'}}, /delivered/],
    [{state: 'failed', notice: {id: 'n', state: 'sent'}}, /did not finish/],
  ]) {
    status = shown;
    const again = mount(request, null);
    let t = await again.settle();
    await click(t, 'Manage');
    t = await again.settle();
    assert.match(text(nodes(manageCardByLabel(t, 'Brief me now')).find(n => n.props.role === 'status')), expected);
    again.unmount();
  }

  fail = true;
  status = {state: 'idle'};
  const bad = mount(request, null);
  tree = await bad.settle();
  await click(tree, 'Manage');
  tree = await bad.settle();
  click(card(), 'Brief me now');
  await flush();
  tree = await bad.settle();
  assert.match(text(alerts(card()).at(-1)), /paused/);
  bad.unmount();

  const none = mount(async (path, scope, options) => path === '/settings' ? settingsWrites(['brief']) : request(path, scope, options), null);
  tree = await none.settle();
  await click(tree, 'Manage');
  tree = await none.settle();
  assert.equal(manageCardByLabel(tree, 'Brief me now'), undefined, 'no capability, no card');
  none.unmount();
});

test('Controls card: wake buttons POST empty bodies once, Allow again posts the topic, preview and activity are read-only and grouped by day', async () => {
  const posts = [];
  const held = deferred();
  const request = async (path, scope, options) => {
    if (path === '/settings') return settingsWrites(['preferences']);
    if (path === '/ops' && !options) return {jobs: [{key: 'memory-upkeep', enabled: true, last_status: 'ok', last_end: 1700000000, paused_until: null}],
      topics: [{topic: 'visa', reason: 'cooldown_active', until: 1700600000, rated: false},
      {topic: 'stopped one', reason: 'cooldown_active', until: 1700600000, rated: true}]};
    if (path === '/ops/scan') { posts.push([path, options]); return held.promise; }
    if (path === '/ops/topics/allow') { posts.push([path, options]); return {result: 'allowed', topic: 'visa'}; }
    if (path === '/preview') return {patrol: {issued: {id: 'p1', items: 2, until: 1700000900}, paused_until: null}, intake: {issued: null, paused_until: null},
      waiting: {signals: 3, notices: 1, sources_due: 0}};
    if (path.startsWith('/activity')) return {items: [{at: 1700000100, type: 'delivery', id: 'n1', category: 'patrol', day: '2023-11-14'},
      {at: 1700000000, type: 'ops', action: 'scan', target: 'memory-upkeep', result: 'woken', day: '2023-11-14'},
      {at: 1699900000, type: 'run', job: 'intake', state: 'ok', day: '2023-11-13'}], total: 3, next_cursor: null};
    if (path.startsWith('/notices') || path.startsWith('/commitments')) return {items: [], total: 0, next_cursor: null, complete: true};
    return api()(path);
  };
  const page = mount(request, null);
  let tree = await page.settle();
  await click(tree, 'Manage');
  tree = await page.settle();
  const card = () => manageCardByLabel(tree, 'Controls and activity');
  assert.ok(card());
  assert.match(text(card()), /memory-upkeep: on, last ok/);
  assert.ok(buttonIn(card(), 'Allow again').props['aria-label'] === 'Allow again: visa');
  assert.equal(buttons(card()).filter(b => text(b) === 'Allow again').length, 1, 'a rated topic has no Allow again');
  assert.match(text(card()), /stopped one rests until .* because you rated it/);
  assert.equal(buttons(card()).filter(b => text(b) === 'Brief me now').length, 0, 'Brief me now is the summary card only');
  click(card(), 'Scan open items now');
  click(card(), 'Scan open items now');
  tree = await page.settle();
  assert.equal(posts.length, 1, 'a second press while pending sends nothing');
  assert.deepEqual(posts[0], ['/ops/scan', {method: 'POST'}], 'wake sends an empty body');
  assert.equal(card().props['aria-busy'], true);
  held.resolve({result: 'woken', job: 'memory-upkeep'});
  await flush();
  tree = await page.settle();
  assert.ok(nodes(card()).some(n => n.props.role === 'status' && /Asked memory-upkeep to run now/.test(text(n))));
  await click(card(), 'Allow again');
  tree = await page.settle();
  assert.deepEqual(posts[1], ['/ops/topics/allow', {method: 'POST', body: {topic: 'visa'}}]);
  await click(card(), 'Preview packets');
  tree = await page.settle();
  assert.match(text(card()), /patrol: 2 items out/);
  assert.match(text(card()), /Waiting: 3 messages, 1 notices, 0 sources due/);
  await click(card(), 'Show activity');
  tree = await page.settle();
  const region = nodes(card()).find(n => n.props['aria-label'] === 'Activity timeline');
  assert.ok(region);
  assert.equal(region.props['aria-live'], 'polite');
  assert.equal(typeof region.props.ref, 'function', 'the results region takes focus');
  assert.deepEqual(nodes(region).filter(n => n.tag === 'h4').map(text), ['2023-11-14', '2023-11-13']);
  assert.equal(posts.length, 2, 'preview and activity are reads only');
  page.unmount();
});

test('Notices and commitments Load more append by cursor; finished commitments load more with state=all', async () => {
  const notice = (id, title) => ({id, state: 'sent', kind: 'tell', priority: 'ordinary', topic: 'news', category: 'patrol',
    rateable: true, rating: null, sent_at: 1700000000, title, text: 'Body'});
  const commitment = (id, what, state = 'open') => ({id, what, kind: 'reminder', state, due_at: 1700003600, created: 1699900000, reminded_at: null});
  const n1 = notice('n1', 'First notice'), n2 = notice('n2', 'Second notice');
  const c1 = commitment('c1', 'First commitment'), c2 = commitment('c2', 'Second commitment'), c3 = commitment('c3', 'Finished commitment', 'done');
  const calls = [];
  const request = async (path, scope, options) => {
    calls.push({path, options});
    if (path === '/settings') return settingsWrites(['preferences']);
    const params = new URLSearchParams(path.split('?')[1] || '');
    if (path.startsWith('/notices')) {
      return params.get('cursor') === '1'
        ? {items: [n2], total: 2, next_cursor: null, complete: true}
        : {items: [n1], total: 2, next_cursor: '1', complete: false};
    }
    if (path.startsWith('/commitments')) {
      if (params.get('state') === 'all')
        return params.get('cursor') === '1'
          ? {items: [c3], total: 2, next_cursor: null, complete: true}
          : {items: [c1], total: 2, next_cursor: '1', complete: false};
      return params.get('cursor') === '1'
        ? {items: [c2], total: 2, next_cursor: null, complete: true}
        : {items: [c1], total: 2, next_cursor: '1', complete: false};
    }
    return api()(path);
  };
  const page = mount(request, null);
  let tree = await page.settle();
  await click(tree, 'Manage');
  tree = await page.settle();
  assert.ok(rowWith(tree, 'Recent notices', 'First notice'));
  assert.equal(rowWith(tree, 'Recent notices', 'Second notice'), undefined);
  await click(manageCardByLabel(tree, 'Recent notices'), 'Load more');
  tree = await page.settle();
  assert.equal(calls.filter(c => c.path.startsWith('/notices')).at(-1).path, '/notices?limit=25&cursor=1');
  assert.ok(rowWith(tree, 'Recent notices', 'First notice'));
  assert.ok(rowWith(tree, 'Recent notices', 'Second notice'), 'Load more appends');
  assert.equal(buttonIn(manageCardByLabel(tree, 'Recent notices'), 'Load more notices'), undefined);
  tree = await goTo(page, 'Commitments');
  assert.ok(rowWith(tree, 'Commitments', 'First commitment'));
  await click(manageCardByLabel(tree, 'Commitments'), 'Load more');
  tree = await page.settle();
  assert.equal(calls.filter(c => c.path.startsWith('/commitments')).at(-1).path, '/commitments?limit=25&state=open&cursor=1');
  assert.ok(rowWith(tree, 'Commitments', 'Second commitment'), 'Load more appends commitments');
  await click(manageCardByLabel(tree, 'Commitments'), 'Show finished');
  tree = await page.settle();
  assert.equal(calls.filter(c => c.path.startsWith('/commitments')).at(-1).path, '/commitments?limit=25&state=all');
  assert.ok(rowWith(tree, 'Commitments', 'First commitment'));
  assert.equal(rowWith(tree, 'Commitments', 'Finished commitment'), undefined);
  await click(manageCardByLabel(tree, 'Commitments'), 'Load more');
  tree = await page.settle();
  assert.equal(calls.filter(c => c.path.startsWith('/commitments')).at(-1).path, '/commitments?limit=25&state=all&cursor=1');
  assert.ok(rowWith(tree, 'Commitments', 'Finished commitment'));
  assert.ok(buttonIn(manageCardByLabel(tree, 'Commitments'), 'Hide finished'));
  page.unmount();
});

test('Notices and commitments cards show their own loading status while requests are pending', async () => {
  const nGet = deferred(), cGet = deferred();
  const request = async path => {
    if (path === '/settings') return settingsWrites(['preferences']);
    if (path.startsWith('/notices')) return nGet.promise;
    if (path.startsWith('/commitments')) return cGet.promise;
    return api()(path);
  };
  const page = mount(request, null);
  let tree = await page.settle();
  await click(tree, 'Manage');
  tree = await page.settle();
  assert.ok(nodes(manageCardByLabel(tree, 'Recent notices')).some(n => n.props.role === 'status' && text(n) === 'Loading recent notices…'));
  assert.equal(manageCardByLabel(tree, 'Recent notices').props['aria-busy'], true);
  tree = await goTo(page, 'Commitments');
  assert.ok(nodes(manageCardByLabel(tree, 'Commitments')).some(n => n.props.role === 'status' && text(n) === 'Loading commitments…'));
  assert.equal(manageCardByLabel(tree, 'Commitments').props['aria-busy'], true);
  nGet.resolve({items: [], total: 0, next_cursor: null, complete: true});
  cGet.resolve({items: [], total: 0, next_cursor: null, complete: true});
  await flush();
  tree = await page.settle();
  assert.equal(manageCardByLabel(tree, 'Commitments').props['aria-busy'], undefined);
  assert.match(text(manageCardByLabel(tree, 'Commitments')), /No open commitments/);
  tree = await goTo(page, 'Manage');
  assert.equal(manageCardByLabel(tree, 'Recent notices').props['aria-busy'], undefined);
  assert.match(text(manageCardByLabel(tree, 'Recent notices')), /No recent notices/);
  page.unmount();
});

test('Per-card load and action errors show role=alert with Retry that retries the failed request', async () => {
  let noticesFail = true, commitsFail = true, feedbackFail = true, resetFail = true;
  const model = {id: 'notice-1', state: 'sent', kind: 'tell', priority: 'ordinary', topic: 'news', category: 'patrol',
    rateable: true, rating: null, sent_at: 1700000000, title: 'Server disk is almost full', text: 'Disk at 92%.'};
  const open = {id: 'commit-1', what: 'Pay the rent', kind: 'reminder', state: 'open', due_at: 1700003600, created: 1699900000, reminded_at: null};
  const request = async (path, scope, options) => {
    if (path === '/settings') return settingsWrites(['preferences']);
    if (path.startsWith('/notices') && path.includes('feedback')) {
      if (feedbackFail) { feedbackFail = false; throw Object.assign(new Error('Forbidden'), {status: 403, detail: {code: 'permission_denied', message: 'this notice cannot be rated'}}); }
      return {result: 'recorded', id: model.id, value: options.body.value};
    }
    if (path.startsWith('/notices')) {
      if (noticesFail) { noticesFail = false; throw Object.assign(new Error('Not Found'), {status: 404, detail: {code: 'not_found', message: 'notice data unavailable'}}); }
      return {items: [model], total: 1, next_cursor: null, complete: true};
    }
    if (path.startsWith('/commitments')) {
      if (commitsFail) { commitsFail = false; throw Object.assign(new Error('Down'), {status: 503, detail: {code: 'host_unavailable', message: 'commitments unavailable now'}}); }
      return {items: [open], total: 1, next_cursor: null, complete: true};
    }
    if (path === '/learning/reset') {
      if (resetFail) { resetFail = false; throw Object.assign(new Error('Busy'), {status: 503, detail: {code: 'host_unavailable', message: 'Muse is installing or upgrading; try again in a minute'}}); }
      return {ok: true, result: 'reset'};
    }
    return api()(path);
  };
  const page = mount(request, null);
  let tree = await page.settle();
  await click(tree, 'Manage');
  tree = await page.settle();
  const noticeCard = () => manageCardByLabel(tree, 'Recent notices');
  const commitCard = () => manageCardByLabel(tree, 'Commitments');
  const learningCard = () => manageCardByLabel(tree, 'Learned quieting');
  assert.match(text(alerts(noticeCard()).at(-1) || ''), /Could not load recent notices\..*notice data unavailable/);
  tree = await goTo(page, 'Commitments');
  assert.match(text(alerts(commitCard()).at(-1) || ''), /Could not load commitments\..*commitments unavailable now/);
  tree = await goTo(page, 'Manage');
  await click(noticeCard(), 'Retry');
  tree = await page.settle();
  assert.ok(rowWith(tree, 'Recent notices', 'Server disk is almost full'));
  assert.equal(alerts(noticeCard()).length, 0);
  tree = await goTo(page, 'Commitments');
  assert.match(text(alerts(commitCard())[0] || ''), /commitments unavailable now/, 'the other card keeps its own error');
  await click(commitCard(), 'Retry');
  tree = await page.settle();
  assert.ok(rowWith(tree, 'Commitments', 'Pay the rent'));
  assert.equal(alerts(commitCard()).length, 0);

  tree = await goTo(page, 'Manage');
  await click(rowWith(tree, 'Recent notices', 'Server disk is almost full'), 'Useful');
  tree = await page.settle();
  let alert = alerts(noticeCard()).at(-1);
  assert.ok(alert, 'action error shown in the notices card');
  assert.match(text(alert), /Could not record your rating\..*this notice cannot be rated/);
  await click(alert, 'Retry');
  tree = await page.settle();
  assert.equal(alerts(noticeCard()).length, 0);
  assert.equal(buttonIn(rowWith(tree, 'Recent notices', 'Server disk is almost full'), 'Useful').props['aria-pressed'], true);

  await click(learningCard(), 'Reset learning');
  tree = await page.settle();
  let confirm = nodes(learningCard()).find(n => n.props['aria-label'] === 'Confirm resetting learned quieting');
  await click(confirm, 'Confirm reset');
  tree = await page.settle();
  alert = alerts(learningCard()).at(-1);
  assert.ok(alert);
  assert.match(text(alert), /Could not reset learned quieting\..*Muse is installing or upgrading/);
  await click(alert, 'Retry');
  tree = await page.settle();
  assert.equal(alerts(learningCard()).length, 0);
  assert.ok(nodes(learningCard()).some(n => n.props.role === 'status' && text(n) === 'Learned quieting reset.'));
  page.unmount();
});

test('Capability gating shows write controls for the card token or preferences, keeps read-only cards, and hides reset when absent', async () => {
  const model = {id: 'notice-1', state: 'sent', kind: 'tell', priority: 'ordinary', topic: 'news', category: 'patrol',
    rateable: true, rating: null, sent_at: 1700000000, title: 'Server disk is almost full', text: 'Body'};
  const open = {id: 'commit-1', what: 'Pay the rent', kind: 'reminder', state: 'open', due_at: 1700003600, created: 1699900000, reminded_at: null};
  const cases = [
    {writes: ['preferences'], notices: true, commits: true, reset: true},
    {writes: ['notices', 'commitments'], notices: true, commits: true, reset: false},
    {writes: ['notices'], notices: true, commits: false, reset: false},
    {writes: ['commitments'], notices: false, commits: true, reset: false},
    {writes: ['learning'], notices: false, commits: false, reset: true},
    {writes: ['brief'], notices: false, commits: false, reset: false},
    {writes: [], notices: false, commits: false, reset: false},
  ];
  for (const c of cases) {
    const request = async path => {
      if (path === '/settings') return settingsWrites(c.writes);
      if (path.startsWith('/notices')) return {items: [model], total: 1, next_cursor: null, complete: true};
      if (path.startsWith('/commitments')) return {items: [open], total: 1, next_cursor: null, complete: true};
      return api()(path);
    };
    const page = mount(request, null);
    let tree = await page.settle();
    await click(tree, 'Manage');
    tree = await page.settle();
    const noticeCard = manageCardByLabel(tree, 'Recent notices');
    assert.ok(noticeCard, 'read-only notices card renders for ' + JSON.stringify(c.writes));
    assert.ok(text(noticeCard).includes('Server disk is almost full'));
    assert.deepEqual(buttons(rowWith(tree, 'Recent notices', 'Server disk is almost full')).map(text),
      c.notices ? ['Useful', 'Not useful', 'Stop'] : [], 'notice write controls for ' + JSON.stringify(c.writes));
    tree = await goTo(page, 'Commitments');
    const commitCard = manageCardByLabel(tree, 'Commitments');
    assert.ok(commitCard, 'read-only commitments card renders for ' + JSON.stringify(c.writes));
    assert.ok(text(commitCard).includes('Pay the rent'));
    assert.deepEqual(buttons(rowWith(tree, 'Commitments', 'Pay the rent')).map(text),
      c.commits ? ['Done', 'Drop', 'Forget'] : [], 'commitment write controls for ' + JSON.stringify(c.writes));
    tree = await goTo(page, 'Manage');
    assert.equal(Boolean(manageCardByLabel(tree, 'Learned quieting')), c.reset, 'reset card for ' + JSON.stringify(c.writes));
    page.unmount();
  }
});

test('Empty notices and commitments cards explain themselves in both open and finished views', async () => {
  const request = async path => {
    if (path === '/settings') return settingsWrites(['preferences']);
    if (path.startsWith('/notices') || path.startsWith('/commitments')) return {items: [], total: 0, next_cursor: null, complete: true};
    return api()(path);
  };
  const page = mount(request, null);
  let tree = await page.settle();
  await click(tree, 'Manage');
  tree = await page.settle();
  assert.match(text(manageCardByLabel(tree, 'Recent notices')), /No recent notices/);
  tree = await goTo(page, 'Commitments');
  assert.match(text(manageCardByLabel(tree, 'Commitments')), /No open commitments/);
  await click(manageCardByLabel(tree, 'Commitments'), 'Show finished');
  tree = await page.settle();
  assert.match(text(manageCardByLabel(tree, 'Commitments')), /No commitments yet/);
  page.unmount();
});

test('Changing profile clears open confirms and ignores a late action response from the old profile', async () => {
  const model = (id, title) => ({id, state: 'sent', kind: 'tell', priority: 'ordinary', topic: 'news', category: 'patrol',
    rateable: true, rating: null, sent_at: 1700000000, title, text: 'Body'});
  const pModel = model('notice-p', 'P notice'), qModel = model('notice-q', 'Q notice');
  const scope = {key: 'host:p', profile: 'p', connection: 'local', label: 'Local · p', current: () => true};
  const request = async (path, s, options) => {
    if (path === '/settings') return settingsWrites(['preferences']);
    if (path.startsWith('/notices')) return {items: [s.profile === 'q' ? qModel : pModel], total: 1, next_cursor: null, complete: true};
    if (path.startsWith('/commitments')) return {items: [], total: 0, next_cursor: null, complete: true};
    return api()(path);
  };
  let page = mount(request, null, scope);
  let tree = await page.settle();
  await click(tree, 'Manage');
  tree = await page.settle();
  await click(rowWith(tree, 'Recent notices', 'P notice'), 'Stop');
  tree = await page.settle();
  assert.ok(nodes(manageCardByLabel(tree, 'Recent notices')).find(n => n.props['aria-label'] === 'Confirm stopping similar notices'));
  scope.key = 'host:q'; scope.profile = 'q';
  page.rerender();
  tree = await page.settle();
  assert.ok(rowWith(tree, 'Recent notices', 'Q notice'));
  assert.equal(rowWith(tree, 'Recent notices', 'P notice'), undefined);
  assert.equal(nodes(manageCardByLabel(tree, 'Recent notices')).find(n => n.props['aria-label'] === 'Confirm stopping similar notices'),
    undefined, 'open confirms clear on profile change');
  page.unmount();

  const scope2 = {key: 'host:p', profile: 'p', connection: 'local', label: 'Local · p', current: () => true};
  let resolveFeedback;
  const request2 = async (path, s, options) => {
    if (path === '/settings') return settingsWrites(['preferences']);
    if (path.startsWith('/notices') && path.includes('feedback')) {
      if (s.profile === 'p') return new Promise(resolve => { resolveFeedback = resolve; });
      return {result: 'recorded', id: qModel.id, value: options.body.value};
    }
    if (path.startsWith('/notices')) return {items: [s.profile === 'q' ? qModel : pModel], total: 1, next_cursor: null, complete: true};
    if (path.startsWith('/commitments')) return {items: [], total: 0, next_cursor: null, complete: true};
    return api()(path);
  };
  page = mount(request2, null, scope2);
  tree = await page.settle();
  await click(tree, 'Manage');
  tree = await page.settle();
  click(rowWith(tree, 'Recent notices', 'P notice'), 'Useful');
  tree = await page.settle();
  scope2.key = 'host:q'; scope2.profile = 'q';
  page.rerender();
  tree = await page.settle();
  assert.ok(rowWith(tree, 'Recent notices', 'Q notice'));
  resolveFeedback({result: 'recorded', id: pModel.id, value: 'useful'});
  await flush();
  tree = await page.settle();
  assert.ok(rowWith(tree, 'Recent notices', 'Q notice'), 'new profile row remains');
  assert.equal(rowWith(tree, 'Recent notices', 'P notice'), undefined, 'late response from the old profile is ignored');
  assert.equal(buttonIn(rowWith(tree, 'Recent notices', 'Q notice'), 'Useful').props['aria-pressed'], false);
  page.unmount();
});

test('Manage merges GET /capabilities writes with settings so live field-name settings writes still enable T10b controls', async () => {
  const model = {id: 'notice-1', state: 'sent', kind: 'tell', priority: 'ordinary', topic: 'news', category: 'patrol',
    rateable: true, rating: null, sent_at: 1700000000, title: 'Server disk is almost full', text: 'Disk at 92%.'};
  const open = {id: 'commit-1', what: 'Pay the rent', kind: 'reminder', state: 'open', due_at: 1700003600, created: 1699900000, reminded_at: null};
  const calls = [];
  let holdCaps = true;
  const heldCaps = deferred();
  const request = async (path, scope, options) => {
    calls.push({path, scope, options});
    if (path === '/settings') return settingsData({brief: false}, {capabilities: {writes: ['brief', 'start_hour']}});
    if (path === '/capabilities') {
      if (holdCaps) { holdCaps = false; return heldCaps.promise; }
      return {profile: 'p', features: ['feed', 'settings'], writes: ['preferences']};
    }
    if (path.startsWith('/notices')) return {items: [model], total: 1, next_cursor: null, complete: true};
    if (path.startsWith('/commitments')) return {items: [open], total: 1, next_cursor: null, complete: true};
    return api()(path);
  };
  const page = mount(request, null);
  let tree = await page.settle();
  await click(tree, 'Manage');
  tree = await page.settle();
  const capCalls = calls.filter(c => c.path === '/capabilities');
  assert.equal(capCalls.length, 1);
  assert.equal(capCalls[0].options, undefined, 'capabilities is a plain read');
  assert.equal(capCalls[0].scope.profile, 'p');
  assert.deepEqual(buttons(rowWith(tree, 'Recent notices', 'Server disk is almost full')).map(text), [],
    'field-name settings writes alone do not enable T10b controls');
  assert.equal(manageCardByLabel(tree, 'Learned quieting'), undefined);
  heldCaps.resolve({profile: 'p', features: ['feed', 'settings'], writes: ['preferences']});
  await flush();
  tree = await page.settle();
  assert.deepEqual(buttons(rowWith(tree, 'Recent notices', 'Server disk is almost full')).map(text), ['Useful', 'Not useful', 'Stop']);
  tree = await goTo(page, 'Commitments');
  assert.deepEqual(buttons(rowWith(tree, 'Commitments', 'Pay the rent')).map(text), ['Done', 'Drop', 'Forget']);
  tree = await goTo(page, 'Manage');
  assert.ok(manageCardByLabel(tree, 'Learned quieting'));
  page.unmount();

  let failSettings = true, failCaps = true;
  const request2 = async (path, scope, options) => {
    calls.push({path, scope, options});
    if (path === '/settings') {
      if (failSettings) { failSettings = false; throw Object.assign(new Error('Down'), {status: 500}); }
      return settingsData({brief: false}, {capabilities: {writes: ['brief', 'start_hour']}});
    }
    if (path === '/capabilities') {
      if (failCaps) { failCaps = false; throw new Error('capabilities down'); }
      return {profile: 'p', features: ['settings'], writes: ['preferences']};
    }
    if (path.startsWith('/notices')) return {items: [model], total: 1, next_cursor: null, complete: true};
    if (path.startsWith('/commitments')) return {items: [open], total: 1, next_cursor: null, complete: true};
    return api()(path);
  };
  const before = calls.length;
  const page2 = mount(request2, null);
  tree = await page2.settle();
  await click(tree, 'Manage');
  tree = await page2.settle();
  assert.ok(rowWith(tree, 'Recent notices', 'Server disk is almost full'), 'a capabilities failure does not break Manage');
  assert.deepEqual(buttons(rowWith(tree, 'Recent notices', 'Server disk is almost full')).map(text), []);
  assert.match(text(alerts(tree).find(n => text(n).includes('Could not load settings')) || ''), /Could not load settings\./);
  await click(tree, 'Retry');
  tree = await page2.settle();
  assert.ok(calls.slice(before).filter(c => c.path === '/capabilities').length >= 2, 'settings Retry re-attempts capabilities');
  assert.deepEqual(buttons(rowWith(tree, 'Recent notices', 'Server disk is almost full')).map(text), ['Useful', 'Not useful', 'Stop']);
  tree = await goTo(page2, 'Commitments');
  assert.deepEqual(buttons(rowWith(tree, 'Commitments', 'Pay the rent')).map(text), ['Done', 'Drop', 'Forget']);
  tree = await goTo(page2, 'Manage');
  assert.ok(manageCardByLabel(tree, 'Learned quieting'));
  page2.unmount();
});

test('Load-more Retry is disabled while an action is pending, and the card unlocks after the action resolves', async () => {
  const model = {id: 'notice-1', state: 'sent', kind: 'tell', priority: 'ordinary', topic: 'news', category: 'patrol',
    rateable: true, rating: null, sent_at: 1700000000, title: 'Server disk is almost full', text: 'Disk at 92%.'};
  const second = {id: 'notice-2', state: 'sent', kind: 'tell', priority: 'ordinary', topic: 'news', category: 'patrol',
    rateable: true, rating: null, sent_at: 1699990000, title: 'Second notice', text: 'More.'};
  const calls = [];
  let holdMore = true, holdAction = true;
  const more = deferred(), action = deferred();
  const request = async (path, scope, options) => {
    calls.push({path, options});
    if (path === '/settings') return settingsWrites(['preferences']);
    if (path === '/capabilities') return {profile: 'p', features: [], writes: ['preferences']};
    if (path.startsWith('/notices') && path.includes('feedback')) {
      if (holdAction) { holdAction = false; return action.promise; }
      return {result: 'recorded', id: model.id, value: options.body.value};
    }
    if (path.startsWith('/notices')) {
      const params = new URLSearchParams(path.split('?')[1]);
      if (params.get('cursor') === '1') {
        if (holdMore) { holdMore = false; return more.promise; }
        return {items: [second], total: 2, next_cursor: null, complete: true};
      }
      return {items: [model], total: 2, next_cursor: '1', complete: false};
    }
    if (path.startsWith('/commitments')) return {items: [], total: 0, next_cursor: null, complete: true};
    return api()(path);
  };
  const page = mount(request, null);
  let tree = await page.settle();
  await click(tree, 'Manage');
  tree = await page.settle();
  click(manageCardByLabel(tree, 'Recent notices'), 'Load more');
  tree = await page.settle();
  assert.equal(calls.filter(c => c.path === '/notices?limit=25&cursor=1').length, 1);
  click(rowWith(tree, 'Recent notices', 'Server disk is almost full'), 'Useful');
  tree = await page.settle();
  assert.equal(calls.filter(c => c.path.includes('/feedback')).length, 1);
  more.reject(Object.assign(new Error('Down'), {status: 503, detail: {code: 'host_unavailable', message: 'more pages down'}}));
  await flush();
  tree = await page.settle();
  let alert = alerts(manageCardByLabel(tree, 'Recent notices')).at(-1);
  assert.ok(alert);
  assert.match(text(alert), /Could not load more notices\..*more pages down/);
  assert.equal(alert.props.key, 'more-error');
  assert.equal(buttonIn(alert, 'Retry').props.disabled, true, 'load-more Retry disabled while an action is pending');
  assert.equal(buttonIn(manageCardByLabel(tree, 'Recent notices'), 'Load more notices').props.disabled, true);
  assert.equal(buttonIn(rowWith(tree, 'Recent notices', 'Server disk is almost full'), 'Useful').props.disabled, true);
  assert.equal(manageCardByLabel(tree, 'Recent notices').props['aria-busy'], true);
  assertUniqueKeys(manageCardByLabel(tree, 'Recent notices'), 'notices card children');
  action.resolve({result: 'recorded', id: model.id, value: 'useful'});
  await flush();
  tree = await page.settle();
  assert.equal(manageCardByLabel(tree, 'Recent notices').props['aria-busy'], undefined, 'card unlocks after the action resolves');
  assert.equal(buttonIn(rowWith(tree, 'Recent notices', 'Server disk is almost full'), 'Useful').props.disabled, false);
  assert.equal(buttonIn(rowWith(tree, 'Recent notices', 'Server disk is almost full'), 'Useful').props['aria-pressed'], true);
  alert = alerts(manageCardByLabel(tree, 'Recent notices')).at(-1);
  assert.equal(buttonIn(alert, 'Retry').props.disabled, false, 'Retry re-enables once the action is done');
  assertUniqueKeys(manageCardByLabel(tree, 'Recent notices'), 'notices card children');
  await click(alert, 'Retry');
  tree = await page.settle();
  assert.ok(rowWith(tree, 'Recent notices', 'Second notice'));
  assert.equal(alerts(manageCardByLabel(tree, 'Recent notices')).length, 0);
  page.unmount();
});

test('Starting a commitment action clears a stale load-more error; commitments alerts use unique keys and unlock after the action', async () => {
  const make = (id, what, state = 'open') => ({id, what, kind: 'reminder', state, due_at: 1700003600, created: 1, reminded_at: null});
  let openItems = [make('c-1', 'Pay rent'), make('c-2', 'Call bank')];
  const close = deferred();
  let holdClose = true;
  const calls = [];
  const request = async (path, scope, options) => {
    calls.push({path, options});
    if (path === '/settings') return settingsWrites(['preferences']);
    if (path === '/capabilities') return {profile: 'p', features: [], writes: ['preferences']};
    if (path.startsWith('/notices')) return {items: [], total: 0, next_cursor: null, complete: true};
    if (path.startsWith('/commitments') && options) {
      const id = decodeURIComponent(path.split('/')[2]);
      openItems = openItems.filter(item => item.id !== id);
      if (holdClose) { holdClose = false; return close.promise; }
      return {result: 'closed', id, state: options.body.state};
    }
    if (path.startsWith('/commitments')) {
      const params = new URLSearchParams(path.split('?')[1]);
      if (params.get('cursor') === '1') throw Object.assign(new Error('Down'), {status: 503, detail: {code: 'host_unavailable', message: 'more commitments down'}});
      return {items: openItems.slice(0, 1), total: openItems.length, next_cursor: openItems.length > 1 ? '1' : null, complete: openItems.length <= 1};
    }
    return api()(path);
  };
  const page = mount(request, null);
  let tree = await page.settle();
  tree = await goTo(page, 'Commitments');
  await click(manageCardByLabel(tree, 'Commitments'), 'Load more');
  tree = await page.settle();
  let alert = alerts(manageCardByLabel(tree, 'Commitments')).at(-1);
  assert.ok(alert);
  assert.match(text(alert), /Could not load more commitments\..*more commitments down/);
  assert.equal(alert.props.key, 'more-error');
  assert.equal(buttonIn(alert, 'Retry').props.disabled, false);
  assertUniqueKeys(manageCardByLabel(tree, 'Commitments'), 'commitments card children');
  click(rowWith(tree, 'Commitments', 'Pay rent'), 'Done');
  tree = await page.settle();
  assert.equal(alerts(manageCardByLabel(tree, 'Commitments')).length, 0, 'starting an action clears a stale load-more error');
  assert.equal(manageCardByLabel(tree, 'Commitments').props['aria-busy'], true);
  close.resolve({result: 'closed', id: 'c-1', state: 'done'});
  await flush();
  tree = await page.settle();
  assert.equal(manageCardByLabel(tree, 'Commitments').props['aria-busy'], undefined, 'card unlocks after the action resolves');
  assert.equal(rowWith(tree, 'Commitments', 'Pay rent'), undefined);
  assert.ok(rowWith(tree, 'Commitments', 'Call bank'), 'resynced first page reflects server state');
  assert.equal(alerts(manageCardByLabel(tree, 'Commitments')).length, 0);
  page.unmount();
});

test('Close and forget resync commitments from the first page when next_cursor is non-null, in open and finished views', async () => {
  const make = (id, what, state = 'open') => ({id, what, kind: 'reminder', state, due_at: 1700003600, created: 1, reminded_at: null});
  let openItems = [make('c-a', 'Pay rent'), make('c-b', 'Call bank'), make('c-c', 'Book flight'), make('c-d', 'Send form')];
  const doneItem = make('c-done', 'Old task', 'done');
  const calls = [];
  const request = async (path, scope, options) => {
    calls.push({path, options});
    if (path === '/settings') return settingsWrites(['preferences']);
    if (path === '/capabilities') return {profile: 'p', features: [], writes: ['preferences']};
    if (path.startsWith('/notices')) return {items: [], total: 0, next_cursor: null, complete: true};
    if (path.startsWith('/commitments') && options) {
      const parts = path.split('/');
      const id = decodeURIComponent(parts[2]), action = parts[3];
      openItems = openItems.filter(item => item.id !== id);
      if (action === 'close') return {result: 'closed', id, state: options.body.state};
      return {result: 'forgotten', id};
    }
    if (path.startsWith('/commitments')) {
      const params = new URLSearchParams(path.split('?')[1]);
      const items = params.get('state') === 'all' ? [...openItems, doneItem] : openItems;
      const offset = Number(params.get('cursor') || 0), end = offset + 2;
      const slice = items.slice(offset, end);
      const next = end < items.length ? String(end) : null;
      return {items: slice, total: items.length, next_cursor: next, complete: next === null};
    }
    return api()(path);
  };
  const page = mount(request, null);
  let tree = await page.settle();
  tree = await goTo(page, 'Commitments');
  const commitCard = () => manageCardByLabel(tree, 'Commitments');
  const commitGets = () => calls.filter(c => c.path.startsWith('/commitments?') && !c.options).map(c => c.path);
  assert.deepEqual(commitGets(), ['/commitments?limit=25&state=open']);
  assert.ok(rowWith(tree, 'Commitments', 'Pay rent'));
  assert.ok(rowWith(tree, 'Commitments', 'Call bank'));
  assert.equal(rowWith(tree, 'Commitments', 'Book flight'), undefined);

  await click(rowWith(tree, 'Commitments', 'Pay rent'), 'Done');
  await flush();
  tree = await page.settle();
  assert.deepEqual(commitGets(), ['/commitments?limit=25&state=open', '/commitments?limit=25&state=open'],
    'close with next_cursor refreshes from the first page instead of using the stale cursor');
  assert.equal(rowWith(tree, 'Commitments', 'Pay rent'), undefined);
  assert.ok(rowWith(tree, 'Commitments', 'Call bank'));
  assert.ok(rowWith(tree, 'Commitments', 'Book flight'), 'server first page reflects the mutation');
  assert.equal(buttonIn(commitCard(), 'Load more commitments') !== undefined, true, 'fresh page still has next_cursor');
  await click(rowWith(tree, 'Commitments', 'Call bank'), 'Forget');
  tree = await page.settle();
  const confirm = nodes(commitCard()).find(n => n.props['aria-label'] === 'Confirm forgetting this commitment');
  await click(confirm, 'Confirm forget');
  await flush();
  tree = await page.settle();
  assert.deepEqual(commitGets(), ['/commitments?limit=25&state=open', '/commitments?limit=25&state=open', '/commitments?limit=25&state=open']);
  assert.equal(rowWith(tree, 'Commitments', 'Call bank'), undefined);
  assert.ok(rowWith(tree, 'Commitments', 'Book flight'));
  assert.ok(rowWith(tree, 'Commitments', 'Send form'));
  assert.equal(buttonIn(commitCard(), 'Load more commitments'), undefined, 'next_cursor is now null');

  await click(commitCard(), 'Show finished');
  await flush();
  tree = await page.settle();
  assert.equal(commitGets().at(-1), '/commitments?limit=25&state=all');
  assert.ok(rowWith(tree, 'Commitments', 'Book flight'));
  assert.ok(rowWith(tree, 'Commitments', 'Send form'));
  assert.equal(rowWith(tree, 'Commitments', 'Old task'), undefined);
  await click(rowWith(tree, 'Commitments', 'Book flight'), 'Forget');
  tree = await page.settle();
  const confirmAll = nodes(commitCard()).find(n => n.props['aria-label'] === 'Confirm forgetting this commitment');
  await click(confirmAll, 'Confirm forget');
  await flush();
  tree = await page.settle();
  assert.equal(commitGets().at(-1), '/commitments?limit=25&state=all', 'forget in finished view refreshes state=all without a cursor');
  assert.equal(rowWith(tree, 'Commitments', 'Book flight'), undefined);
  assert.ok(rowWith(tree, 'Commitments', 'Send form'));
  assert.ok(rowWith(tree, 'Commitments', 'Old task'));
  assert.ok(commitGets().every(path => !path.includes('cursor=')), 'no stale cursor was ever requested');
  assert.equal(commitCard().props['aria-busy'], undefined);
  page.unmount();
});

test('Load more dedupes appended rows by id for notices and commitments', async () => {
  const notice = id => ({id, state: 'sent', kind: 'tell', priority: 'ordinary', topic: 'news', category: 'patrol',
    rateable: true, rating: null, sent_at: 1700000000, title: 'Notice ' + id, text: 'Body'});
  const commitment = id => ({id, what: 'Commit ' + id, kind: 'reminder', state: 'open', due_at: 1700003600, created: 1, reminded_at: null});
  const request = async path => {
    if (path === '/settings') return settingsWrites(['preferences']);
    if (path === '/capabilities') return {profile: 'p', features: [], writes: ['preferences']};
    const params = new URLSearchParams(path.split('?')[1] || '');
    if (path.startsWith('/notices')) {
      return params.get('cursor') === '1'
        ? {items: [notice('n1'), notice('n2'), notice('n2')], total: 2, next_cursor: null, complete: true}
        : {items: [notice('n1')], total: 2, next_cursor: '1', complete: false};
    }
    if (path.startsWith('/commitments')) {
      return params.get('cursor') === '1'
        ? {items: [commitment('c1'), commitment('c2'), commitment('c2')], total: 2, next_cursor: null, complete: true}
        : {items: [commitment('c1')], total: 2, next_cursor: '1', complete: false};
    }
    return api()(path);
  };
  const page = mount(request, null);
  let tree = await page.settle();
  await click(tree, 'Manage');
  tree = await page.settle();
  await click(manageCardByLabel(tree, 'Recent notices'), 'Load more');
  tree = await page.settle();
  const noticeRows = rowsIn(tree, 'Recent notices');
  assert.equal(noticeRows.length, 2, 'duplicate notice id is not rendered twice');
  assert.deepEqual(noticeRows.map(n => n.props.key), ['n1', 'n2']);
  tree = await goTo(page, 'Commitments');
  await click(manageCardByLabel(tree, 'Commitments'), 'Load more');
  tree = await page.settle();
  const commitRows = rowsIn(tree, 'Commitments');
  assert.equal(commitRows.length, 2, 'duplicate commitment id is not rendered twice');
  assert.deepEqual(commitRows.map(n => n.props.key), ['c1', 'c2']);
  page.unmount();
});

test('Read-only browser loads all six lists from their endpoints, renders plain rows, and offers only Load more', async () => {
  const rows = {
    '/candidates': {items: [{id: 'cand-1', state: 'logged', title: 'Dup item <b>x</b>', source_id: 'mail:work',
      verdict: 'duplicate', why: 'seen within 7 days', do: 'tell', rule: 'newsletter', topic: 'news', at: 1700000000}],
      total: 1, next_cursor: null, complete: true},
    '/assignments': {items: [{id: 'asg-1', state: 'running', goal_id: 'g1', goal_title: 'Ship it', executor: 'worker',
      rule: 'pr', tell: 'tell', opened_at: 1699990000, expected_end: 1700003600, next_check: 1700001000, checked_at: null}],
      total: 1, next_cursor: null, complete: true},
    '/watches': {items: [{id: 'w-1', state: 'active', goal_id: 'g1', goal_title: 'Ship it', key: 'muse-watch-1',
      schedule: '0 * * * *', check: 'check text', expires: 1700100000, last_checked: null}],
      total: 1, next_cursor: null, complete: true},
    '/sources': {items: [{source_id: 'mail:work', state: 'ok', limitation_code: 'quota', health: true, gap: true,
      last_checked: 1700000000, last_success: 1699990000}], total: 1, next_cursor: null, complete: true},
    '/interests': {items: [{id: 'int-1', title: 'Standing desks', state: 'active', created: 1700000000, expires: 1700100000}],
      total: 1, next_cursor: null, complete: true},
    '/annual-dates': {items: [{id: 'ad-1', label: 'Sam birthday', month: 3, day: 5, date: '03-05', kind: 'birthday',
      state: 'active', created: 1700000000, lead: [14, 1, 0]}], total: 1, next_cursor: null, complete: true},
  };
  const calls = [];
  const request = async (path, scope, options) => {
    calls.push({path, options});
    if (path === '/settings') return settingsData({brief: false}, {capabilities: {writes: []}});
    if (path === '/capabilities') return {profile: 'p', features: [], writes: []};
    if (path.startsWith('/notices') || path.startsWith('/commitments')) return {items: [], total: 0, next_cursor: null, complete: true};
    const key = path.split('?')[0];
    if (rows[key]) return rows[key];
    return api()(path);
  };
  const page = mount(request, null);
  let tree = await page.settle();
  await click(tree, 'Manage');
  tree = await page.settle();
  const card = () => manageCardByLabel(tree, 'Read-only browser');
  const selector = () => nodes(card()).find(n => n.tag === 'select' && n.props.id === 'muse-browser-list');
  assert.ok(card(), 'browser card renders even when writes are unavailable');
  const label = nodes(card()).find(n => n.tag === 'label' && n.props.htmlFor === selector().props.id);
  assert.ok(label && /Browse list/.test(text(label)), 'selector has a label');
  assert.deepEqual(nodes(selector()).filter(n => n.tag === 'option').map(n => [n.props.value, text(n)]),
    [['candidates', 'Candidates'], ['assignments', 'Assignments'], ['watches', 'Watches'], ['sources', 'Sources'],
      ['interests', 'Interests'], ['annual-dates', 'Annual dates']]);
  assert.equal(selector().props.value, 'candidates');
  assert.equal(calls.filter(c => c.path === '/candidates?limit=25').length, 1);
  let shown = text(card());
  for (const part of ['Dup item <b>x</b>', 'seen within 7 days', 'duplicate', 'tell', 'newsletter', 'mail:work', 'logged']) {
    assert.ok(shown.includes(part), part);
  }
  assert.match(shown, /[A-Z][a-z]{2} \d+ \d\d:\d\d/, 'epoch seconds render as readable local time');
  assert.ok(!nodes(card()).some(n => n.props.dangerouslySetInnerHTML), 'rows are plain text');
  const expected = {
    assignments: ['/assignments?limit=25', ['Ship it', 'Executor worker', 'Rule pr', 'running', 'Goal g1']],
    watches: ['/watches?limit=25', ['Ship it', 'Schedule 0 * * * *', 'Check check text', 'active']],
    sources: ['/sources?limit=25', ['mail:work', 'ok', 'quota', 'Gap', 'Health alert', 'Checked', 'Last success']],
    interests: ['/interests?limit=25', ['Standing desks', 'active', 'Created', 'Expires']],
    'annual-dates': ['/annual-dates?limit=25', ['Sam birthday', 'birthday', '03-05', 'Lead 14, 1, 0 days', 'active']],
  };
  for (const [id, [path, needles]] of Object.entries(expected)) {
    selector().props.onChange({target: {value: id}});
    tree = await page.settle();
    assert.equal(selector().props.value, id);
    assert.ok(calls.some(c => c.path === path), 'requested ' + path);
    const body = text(card());
    for (const part of needles) assert.ok(body.includes(part), id + ' shows ' + part + ' in ' + body);
  }
  assert.equal(calls.filter(c => c.options).length, 0, 'the browser issues no writes');
  assert.deepEqual(buttons(card()), [], 'no buttons without next_cursor');
  page.unmount();
});

test('Read-only browser shows loading status, friendly empty text per list, and resets to Candidates after leaving Manage', async () => {
  const empties = {
    candidates: 'No candidates logged',
    assignments: 'No assignments yet',
    watches: 'No watches',
    sources: 'No sources recorded yet',
    interests: 'No interests yet',
    'annual-dates': 'No annual dates saved',
  };
  let release;
  let candidateGets = 0;
  const request = async path => {
    if (path === '/settings') return settingsData({brief: false}, {capabilities: {writes: []}});
    if (path === '/capabilities') return {profile: 'p', features: [], writes: []};
    if (path.startsWith('/notices') || path.startsWith('/commitments')) return {items: [], total: 0, next_cursor: null, complete: true};
    if (path.startsWith('/candidates')) {
      candidateGets++;
      if (!release) return new Promise(resolve => { release = resolve; });
      return {items: [], total: 0, next_cursor: null, complete: true};
    }
    return {items: [], total: 0, next_cursor: null, complete: true};
  };
  const page = mount(request, null);
  let tree = await page.settle();
  await click(tree, 'Manage');
  tree = await page.settle();
  const card = () => manageCardByLabel(tree, 'Read-only browser');
  assert.ok(nodes(card()).some(n => n.props.role === 'status' && text(n) === 'Loading candidates…'));
  assert.equal(card().props['aria-busy'], true);
  release({items: [], total: 0, next_cursor: null, complete: true});
  await flush();
  tree = await page.settle();
  assert.equal(card().props['aria-busy'], undefined);
  for (const [id, phrase] of Object.entries(empties)) {
    const select = nodes(card()).find(n => n.tag === 'select' && n.props.id === 'muse-browser-list');
    select.props.onChange({target: {value: id}});
    tree = await page.settle();
    assert.ok(text(card()).includes(phrase), id + ' empty text in ' + text(card()));
  }
  await click(tree, 'Findings');
  tree = await page.settle();
  assert.equal(manageCardByLabel(tree, 'Read-only browser'), undefined, 'leaving Manage clears the browser');
  const before = candidateGets;
  await click(tree, 'Manage');
  tree = await page.settle();
  const select = nodes(card()).find(n => n.tag === 'select' && n.props.id === 'muse-browser-list');
  assert.equal(select.props.value, 'candidates', 're-entering Manage starts at Candidates');
  assert.equal(candidateGets, before + 1);
  assert.ok(text(card()).includes('No candidates logged'));
  page.unmount();
});

test('Read-only browser load errors show role=alert with Retry that re-requests the list', async () => {
  let fail = true, candidateGets = 0;
  const request = async path => {
    if (path === '/settings') return settingsData({brief: false}, {capabilities: {writes: []}});
    if (path === '/capabilities') return {profile: 'p', features: [], writes: []};
    if (path.startsWith('/notices') || path.startsWith('/commitments')) return {items: [], total: 0, next_cursor: null, complete: true};
    if (path.startsWith('/candidates')) {
      candidateGets++;
      if (fail) {
        fail = false;
        throw Object.assign(new Error('Down'), {status: 503, detail: {code: 'host_unavailable', message: 'candidates unavailable now'}});
      }
      return {items: [{id: 'c-1', state: 'logged', title: 'Recovered candidate'}], total: 1, next_cursor: null, complete: true};
    }
    return api()(path);
  };
  const page = mount(request, null);
  let tree = await page.settle();
  await click(tree, 'Manage');
  tree = await page.settle();
  const card = () => manageCardByLabel(tree, 'Read-only browser');
  assert.match(text(alerts(card()).at(-1) || ''), /Could not load candidates\..*candidates unavailable now/);
  await click(card(), 'Retry');
  tree = await page.settle();
  assert.equal(candidateGets, 2);
  assert.ok(text(card()).includes('Recovered candidate'));
  assert.equal(alerts(card()).length, 0);
  page.unmount();
});

test('Read-only browser Load more uses cursor, disables while pending, retries errors and dedupes appended rows', async () => {
  const candidate = (id, title) => ({id, state: 'logged', title, verdict: 'duplicate', why: 'why', do: 'skip', at: 1700000000});
  const calls = [];
  let holdFirst = true;
  const firstMore = deferred();
  const request = async (path, scope, options) => {
    calls.push({path, options});
    if (path === '/settings') return settingsData({brief: false}, {capabilities: {writes: []}});
    if (path === '/capabilities') return {profile: 'p', features: [], writes: []};
    if (path.startsWith('/notices') || path.startsWith('/commitments')) return {items: [], total: 0, next_cursor: null, complete: true};
    if (path.startsWith('/candidates')) {
      const params = new URLSearchParams(path.split('?')[1]);
      if (params.get('cursor') === '1') {
        if (holdFirst) { holdFirst = false; return firstMore.promise; }
        return {items: [candidate('c-1', 'First candidate'), candidate('c-2', 'Second candidate'), candidate('c-2', 'Second candidate')],
          total: 2, next_cursor: null, complete: true};
      }
      return {items: [candidate('c-1', 'First candidate')], total: 2, next_cursor: '1', complete: false};
    }
    return api()(path);
  };
  const page = mount(request, null);
  let tree = await page.settle();
  await click(tree, 'Manage');
  tree = await page.settle();
  const card = () => manageCardByLabel(tree, 'Read-only browser');
  assert.ok(rowWith(tree, 'Read-only browser', 'First candidate'));
  assert.equal(buttonIn(card(), 'Load more candidates').props.disabled, false);
  click(card(), 'Load more');
  tree = await page.settle();
  assert.equal(calls.filter(c => c.path === '/candidates?limit=25&cursor=1').length, 1);
  assert.equal(buttonIn(card(), 'Load more candidates').props.disabled, true, 'disabled while pending');
  assert.equal(card().props['aria-busy'], true);
  firstMore.reject(Object.assign(new Error('Down'), {status: 503, detail: {code: 'host_unavailable', message: 'more candidates down'}}));
  await flush();
  tree = await page.settle();
  let alert = alerts(card()).at(-1);
  assert.ok(alert);
  assert.equal(alert.props.key, 'more-error');
  assert.match(text(alert), /Could not load more candidates\..*more candidates down/);
  assert.equal(buttonIn(alert, 'Retry').props.disabled, false);
  assert.equal(card().props['aria-busy'], undefined);
  assertUniqueKeys(card(), 'browser card children');
  await click(alert, 'Retry');
  tree = await page.settle();
  const rowNodes = rowsIn(tree, 'Read-only browser');
  assert.equal(rowNodes.length, 2, 'duplicate id appended once');
  assert.deepEqual(rowNodes.map(n => n.props.key), ['c-1', 'c-2']);
  assert.ok(text(card()).includes('Second candidate'));
  assert.equal(alerts(card()).length, 0);
  assert.equal(buttonIn(card(), 'Load more candidates'), undefined, 'no Load more without next_cursor');
  assert.equal(calls.filter(c => c.path === '/candidates?limit=25&cursor=1').length, 2);
  assert.equal(calls.filter(c => c.options).length, 0);
  page.unmount();
});

test('Read-only browser ignores late responses after profile or connection change', async () => {
  const candidate = (id, title) => ({id, state: 'logged', title, source_id: null, verdict: null, why: null, do: null,
    rule: null, topic: null, at: null});
  for (const change of ['profile', 'connection']) {
    const scope = {key: 'host:p', profile: 'p', connection: 'local', label: 'Local · p', current: () => true};
    const held = deferred();
    let useHeld = true;
    const request = async (path, s) => {
      if (path === '/settings') return settingsData({brief: false}, {capabilities: {writes: []}});
      if (path === '/capabilities') return {profile: s.profile, features: [], writes: []};
      if (path.startsWith('/notices') || path.startsWith('/commitments')) return {items: [], total: 0, next_cursor: null, complete: true};
      if (path.startsWith('/candidates')) {
        if (useHeld) { useHeld = false; return held.promise; }
        return {items: [candidate('new-1', 'New candidate')], total: 1, next_cursor: null, complete: true};
      }
      return api()(path);
    };
    const page = mount(request, null, scope);
    let tree = await page.settle();
    await click(tree, 'Manage');
    tree = await page.settle();
    if (change === 'profile') { scope.key = 'host:q'; scope.profile = 'q'; }
    else { scope.key = 'host:p:ssh'; scope.connection = 'ssh'; }
    page.rerender();
    tree = await page.settle();
    assert.ok(rowWith(tree, 'Read-only browser', 'New candidate'));
    held.resolve({items: [candidate('old-1', 'Old candidate')], total: 1, next_cursor: null, complete: true});
    await flush();
    tree = await page.settle();
    assert.ok(rowWith(tree, 'Read-only browser', 'New candidate'), change + ': new row stays');
    assert.equal(rowWith(tree, 'Read-only browser', 'Old candidate'), undefined, change + ': late response is ignored');
    page.unmount();
  }
});

test('Read-only browser needs no capability check, shows only Load more, and issues no write requests', async () => {
  const row = {id: 'c-1', state: 'logged', title: 'Candidate one', why: null, do: null, rule: null, topic: null, source_id: null, at: null};
  const calls = [];
  const failing = async (path, scope, options) => {
    calls.push({path, options});
    if (path === '/settings' || path === '/capabilities') throw new Error('settings down');
    if (path.startsWith('/notices') || path.startsWith('/commitments')) return {items: [], total: 0, next_cursor: null, complete: true};
    if (path.startsWith('/candidates')) return {items: [row], total: 2, next_cursor: '1', complete: false};
    return api()(path);
  };
  let page = mount(failing, null);
  let tree = await page.settle();
  await click(tree, 'Manage');
  tree = await page.settle();
  let card = manageCardByLabel(tree, 'Read-only browser');
  assert.ok(card, 'browser renders when settings and capabilities fail');
  assert.ok(text(card).includes('Candidate one'));
  assert.deepEqual(buttons(card).map(text), ['Load more'], 'only the read-only Load more button');
  assert.equal(calls.filter(c => c.options).length, 0, 'no write request is issued');
  page.unmount();

  const writesAll = ['brief', 'start_hour', 'end_hour', 'ordinary_per_day', 'time_sensitive_per_day', 'urgent_per_day', 'blocked_topics', 'notices', 'commitments', 'learning'];
  const full = async (path, scope, options) => {
    calls.push({path, options});
    if (path === '/settings') return settingsFull({writes: writesAll});
    if (path === '/capabilities') return {profile: 'p', features: ['settings'], writes: writesAll};
    if (path.startsWith('/notices') || path.startsWith('/commitments')) return {items: [], total: 0, next_cursor: null, complete: true};
    if (path.startsWith('/candidates')) return {items: [row], total: 2, next_cursor: '1', complete: false};
    return api()(path);
  };
  const before = calls.length;
  page = mount(full, null);
  tree = await page.settle();
  await click(tree, 'Manage');
  tree = await page.settle();
  card = manageCardByLabel(tree, 'Read-only browser');
  assert.deepEqual(buttons(card).map(text), ['Load more'], 'write capabilities add no browser controls');
  const browserCalls = calls.slice(before).filter(c => /^\/(candidates|assignments|watches|sources|interests|annual-dates)\?/.test(c.path));
  assert.ok(browserCalls.length >= 1);
  assert.ok(browserCalls.every(c => c.options === undefined), 'browser list calls are plain GETs');
  const methods = calls.slice(before).filter(c => c.options && c.options.method);
  assert.equal(methods.length, 0, 'merely loading Manage issues no writes');
  page.unmount();
});

test('Manage renders an expanded static help card "What can Muse do?" without calling the API', async () => {
  const calls = [];
  const request = async (path, scope, options) => {
    calls.push({path, options});
    throw new Error('offline');
  };
  const page = mount(request, null);
  let tree = await page.settle();
  await click(tree, 'Manage');
  tree = await page.settle();
  const card = manageCardByLabel(tree, 'What can Muse do?');
  assert.ok(card, 'help card renders even when every request fails');
  assert.ok(alerts(tree).some(n => text(n).includes('Could not load settings')), 'settings card keeps its own error state');
  const details = nodes(card).find(n => n.tag === 'details');
  assert.ok(details);
  assert.ok(!details.props.open, 'v0.9 R13: the help fold starts closed under Tools & help');
  details.props.onToggle({target: {open: true}});
  tree = await page.settle();
  assert.equal(nodes(manageCardByLabel(tree, 'What can Muse do?')).find(n => n.tag === 'details').props.open, true, 'it opens on toggle');
  const summary = nodes(details).find(n => n.tag === 'summary');
  assert.ok(summary);
  assert.equal(text(summary), 'What can Muse do?');
  const shown = text(card);
  for (const part of ['goals', 'commitments', 'reminders', 'annual dates', 'research brief', 'Useful',
    'Not useful', 'Stop', '"done"', '"snooze 1h"', '"stop"', 'Manage tab', 'private chat', 'group chats',
    'remind me', 'Want a reminder?', 'repeat', 'prepare', 'exact time', 'quiet hours', 'the Briefing', 'Brief me now', 'weekly plan', 'calendar guard', 'checks the patrol reads',
    'deadline runway', 'meeting prep', 'reply tracking', 'draft replies', 'Interactive', 'set me up again', 'draft you approved'])
    assert.ok(shown.includes(part), part);
  assert.ok(!shown.includes('and never writes to outside services; quoted'), 'the old absolute sentence is gone');
  assert.ok(!/\b(?:notice|goal|commitment|suggestion|signal|interest|finding)-\w+/.test(shown), 'help text has no internal ids');
  assert.ok(!shown.includes('Dashboard') && !shown.includes('Desktop'), 'help text names no reference product');
  assert.ok(!calls.some(c => /help/i.test(c.path)), 'the help card issues no request');
  page.unmount();
});

test('Recent notices show plain rated text for useful, not useful and stop, and code rows stay read-only', async () => {
  const base = {state: 'sent', kind: 'tell', priority: 'ordinary', topic: 'news', category: 'patrol',
    rateable: true, sent_at: 1700000000, text: 'Body text'};
  const rows = [
    {...base, id: 'notice-u', rating: 'useful', title: 'Useful row'},
    {...base, id: 'notice-n', rating: 'not_useful', title: 'Not useful row'},
    {...base, id: 'notice-s', rating: 'stop', title: 'Stopped row'},
    {...base, id: 'notice-c', category: 'health', rateable: false, rating: null, title: 'Code row'},
  ];
  const request = async path => {
    if (path === '/settings') return settingsWrites(['preferences']);
    if (path.startsWith('/notices')) return {items: rows, total: rows.length, next_cursor: null, complete: true};
    if (path.startsWith('/commitments')) return {items: [], total: 0, next_cursor: null, complete: true};
    return api()(path);
  };
  const page = mount(request, null);
  let tree = await page.settle();
  await click(tree, 'Manage');
  tree = await page.settle();
  const rowText = title => text(rowWith(tree, 'Recent notices', title));
  assert.ok(rowText('Useful row').includes('Rated: Useful'));
  assert.ok(rowText('Not useful row').includes('Rated: Not useful'));
  assert.ok(rowText('Stopped row').includes('Rated: Stopped'));
  const usefulRow = rowWith(tree, 'Recent notices', 'Useful row');
  assert.equal(buttonIn(usefulRow, 'Useful').props['aria-pressed'], true);
  assert.equal(buttonIn(usefulRow, 'Not useful').props['aria-pressed'], false);
  assert.equal(buttonIn(rowWith(tree, 'Recent notices', 'Not useful row'), 'Not useful').props['aria-pressed'], true);
  assert.equal(buttonIn(rowWith(tree, 'Recent notices', 'Stopped row'), 'Stop').props['aria-pressed'], true);
  const codeRow = rowWith(tree, 'Recent notices', 'Code row');
  assert.equal(buttons(codeRow).length, 0, 'code-category row has no rating buttons');
  assert.ok(!text(codeRow).includes('Rated:'), 'code row without rating shows no Rated text');
  page.unmount();
});

test('Daily brief shows Next brief only when brief is on and next_brief is a valid local time', async () => {
  const cases = [
    {brief: true, next: '2026-12-21T08:00:00+02:00', expected: 'Next brief: 2026-12-21 08:00'},
    {brief: false, next: '2026-12-21T08:00:00+02:00', expected: null},
    {brief: true, next: null, expected: null},
    {brief: true, next: undefined, expected: null},
    {brief: true, next: 'not a date', expected: null},
    {brief: true, next: '2026-13-45T99:99:00', expected: null},
    {brief: true, next: '2026-12-21T08:00:00+02:00 trailing', expected: null},
  ];
  for (const c of cases) {
    const request = async path => {
      if (path === '/settings') {
        const data = settingsData({brief: c.brief});
        if (c.next !== undefined) data.next_brief = c.next;
        return data;
      }
      if (path.startsWith('/notices') || path.startsWith('/commitments'))
        return {items: [], total: 0, next_cursor: null, complete: true};
      return api()(path);
    };
    const page = mount(request, null);
    let tree = await page.settle();
    await click(tree, 'Manage');
    tree = await page.settle();
    const shown = text(manageCard(tree));
    if (c.expected) assert.ok(shown.includes(c.expected), JSON.stringify(c) + ' showed ' + shown);
    else assert.ok(!shown.includes('Next brief'), JSON.stringify(c) + ' showed ' + shown);
    page.unmount();
  }
});

test('Saving preferences updates the Next brief line from the PUT response and hides it when off or null', async () => {
  let revision = 'r1', brief = false;
  const request = async (path, scope, options) => {
    if (path === '/settings') {
      const data = settingsData({brief}, {}, {revision});
      data.next_brief = null;
      return data;
    }
    if (path === '/preferences') {
      assert.equal(options.method, 'PUT');
      brief = Boolean(options.body.brief);
      revision = revision === 'r1' ? 'r2' : 'r3';
      const next = {revision, values: {brief}, defaults: {brief: false}, fields: ['brief'], parseable: true, valid: true};
      return {preferences: next, next_brief: brief ? '2026-12-21T09:30:00+02:00' : null};
    }
    if (path.startsWith('/notices') || path.startsWith('/commitments'))
      return {items: [], total: 0, next_cursor: null, complete: true};
    return api()(path);
  };
  const page = mount(request, null);
  let tree = await page.settle();
  await click(tree, 'Manage');
  tree = await page.settle();
  assert.ok(!text(manageCard(tree)).includes('Next brief'));
  switchInput(tree).props.onChange({target: {checked: true}});
  tree = await page.settle();
  assert.ok(text(manageCard(tree)).includes('Next brief: 2026-12-21 09:30'));
  switchInput(tree).props.onChange({target: {checked: false}});
  tree = await page.settle();
  assert.ok(!text(manageCard(tree)).includes('Next brief'));
  page.unmount();
});

test('A save response without next_brief keeps the existing Next brief line', async () => {
  const initial = settingsFull({values: {brief: true, start_hour: 9}, revision: 'r1'}).preferences;
  const request = async (path, scope, options) => {
    if (path === '/settings') {
      const data = settingsFull({values: {brief: true, start_hour: 9}, revision: 'r1'});
      data.next_brief = '2026-12-21T08:00:00+02:00';
      return data;
    }
    if (path === '/preferences') return {preferences: savedPrefs(initial, options.body, 'r2')};
    if (path.startsWith('/notices') || path.startsWith('/commitments'))
      return {items: [], total: 0, next_cursor: null, complete: true};
    return api()(path);
  };
  const page = mount(request, null);
  let tree = await page.settle();
  await click(tree, 'Manage');
  tree = await page.settle();
  assert.ok(text(manageCard(tree)).includes('Next brief: 2026-12-21 08:00'));
  changeInput(inputById(tree, 'muse-pref-start-time'), '10:00');
  tree = await page.settle();
  await click(tree, 'Save');
  tree = await page.settle();
  assert.ok(text(manageCard(tree)).includes('Next brief: 2026-12-21 08:00'),
    'absent response next_brief keeps the existing line');
  page.unmount();
});

test('Rows without a title or what render (untitled), never the raw internal id, including aria-labels', async () => {
  const notice = {id: 'notice-raw-9', state: 'sent', kind: 'tell', priority: 'ordinary', topic: 'news',
    category: 'patrol', rateable: true, rating: 'useful', sent_at: 1700000000, title: '', text: 'Detail text'};
  const commit = {id: 'commit-raw-7', what: '', kind: 'reminder', state: 'open', due_at: null,
    created: 1699900000, reminded_at: null};
  const request = async path => {
    if (path === '/settings') return settingsWrites(['preferences']);
    if (path.startsWith('/notices')) return {items: [notice], total: 1, next_cursor: null, complete: true};
    if (path.startsWith('/commitments')) return {items: [commit], total: 1, next_cursor: null, complete: true};
    return api()(path);
  };
  const page = mount(request, null);
  let tree = await page.settle();
  await click(tree, 'Manage');
  tree = await page.settle();
  const noticeRow = rowWith(tree, 'Recent notices', 'Detail text');
  assert.ok(noticeRow);
  assert.ok(text(noticeRow).includes('(untitled)'));
  assert.ok(!text(noticeRow).includes('notice-raw-9'));
  assert.equal(buttonIn(noticeRow, 'Useful').props['aria-label'], 'Useful for (untitled)');
  assert.equal(buttonIn(noticeRow, 'Not useful').props['aria-label'], 'Not useful for (untitled)');
  assert.equal(buttonIn(noticeRow, 'Stop').props['aria-label'], 'Stop notices like (untitled)');
  for (const b of buttons(noticeRow))
    assert.ok(!String(b.props['aria-label'] || '').includes('notice-raw-9'), 'notice id leaked in ' + b.props['aria-label']);
  tree = await goTo(page, 'Commitments');
  const commitRow = rowWith(tree, 'Commitments', '(untitled)');
  assert.ok(commitRow);
  assert.ok(!text(commitRow).includes('commit-raw-7'));
  assert.equal(buttonIn(commitRow, 'Done').props['aria-label'], 'Done: (untitled)');
  assert.equal(buttonIn(commitRow, 'Drop').props['aria-label'], 'Drop: (untitled)');
  assert.equal(buttonIn(commitRow, 'Forget').props['aria-label'], 'Forget: (untitled)');
  for (const b of buttons(commitRow))
    assert.ok(!String(b.props['aria-label'] || '').includes('commit-raw-7'), 'commitment id leaked in ' + b.props['aria-label']);
  page.unmount();
});

// K13-T22: the Desktop notice card.
const directive = read('../ui/directive.js');
const {makeMuseNoticeCard, museNoticeId, museNoticeActions} = new Function(source + directive
  + '\nreturn {makeMuseNoticeCard, museNoticeId, museNoticeActions};')();
const card = (request, attrs = {notice_id: 'notice-abc'}) => mount(request, null, undefined, null,
  (React, useScope) => { const Card = makeMuseNoticeCard(React, useScope, request); return () => Card({attrs}); });

test('notice card takes only a card id from its attributes and only the route bodies from actions', () => {
  assert.equal(museNoticeId({notice_id: 'notice-abc'}), 'notice-abc');
  for (const bad of [undefined, {}, {notice_id: '../x'}, {notice_id: 'a'.repeat(65)}, {notice_id: 3}])
    assert.equal(museNoticeId(bad), null);
  assert.deepEqual(museNoticeActions([{label: 'Yes', body: {choice: 'Yes'}}, {label: 'x', body: {action: 'stop', note: 'n'}},
    {label: 'y', body: {url: 'http://x'}}, null, {body: {action: 'stop'}}]).map(a => a.label), ['Yes']);
});

test('notice card shows text as text, presses once while busy, and reports a refusal', async () => {
  const calls = [];
  let release, state = {status: 'sent', text: '<b>Merge?</b>', actions: [{label: 'Merge', body: {choice: 'Merge'}}]};
  const request = async (path, scope, options) => {
    calls.push([path, options?.method, options?.body]);
    if (!options) return state;
    await new Promise(resolve => { release = resolve; });
    state = {...state, answer: 'Merge', actions: [{label: 'Stop', body: {action: 'stop'}}]};
    return {result: 'recorded'};
  };
  const page = card(request);
  let tree = await page.settle();
  assert.ok(nodes(tree).some(n => n.tag === 'p' && text(n) === '<b>Merge?</b>'));
  assert.ok(!nodes(tree).some(n => n.props.dangerouslySetInnerHTML));
  assert.equal(nodes(tree).find(n => n.props.role === 'group').props['aria-label'], 'Muse notice');
  const first = click(tree, 'Merge');
  tree = await page.settle();
  assert.ok(buttons(tree).every(b => b.props.disabled && b.props.type === 'button'));
  click(tree, 'Merge');
  assert.equal(calls.filter(c => c[1] === 'POST').length, 1);
  assert.deepEqual(calls[1], ['/notices/notice-abc/answer', 'POST', {choice: 'Merge'}]);
  release(); await first; page.rerender();
  tree = await page.settle();
  assert.ok(nodes(tree).some(n => text(n) === 'Saved.'));
  assert.ok(nodes(tree).some(n => text(n) === 'Your answer: Merge'));
  page.unmount();

  const refused = card(async (path, scope, options) => {
    if (!options) return {status: 'sent', text: 'T', actions: [{label: 'Done', body: {action: 'done'}}]};
    throw Object.assign(new Error('409'), {detail: {code: 'conflict', message: 'That commitment is already dropped.'}});
  });
  tree = await refused.settle();
  await click(tree, 'Done');
  refused.rerender();
  tree = await refused.settle();
  assert.equal(text(alerts(tree)[0]), 'That commitment is already dropped.');
  refused.unmount();
});

test('a card without offers keeps the plain actions row', async () => {
  const page = card(async () => ({status: 'sent', text: 'T', actions: [{label: 'Done', body: {action: 'done'}}]}));
  const tree = await page.settle();
  assert.ok(nodes(tree).some(n => n.props.className === 'muse-idea-actions') && !nodes(tree).some(n => String(n.props.className).includes('muse-offers')));
  page.unmount();
});

test('notice card that cannot load keeps its text, says why and offers a retry; a bad id asks for nothing', async () => {
  const page = card(async () => { throw Object.assign(new Error('x'), {detail: 'no such notice'}); },
    {notice_id: 'notice-abc', text: '<b>Pay rent</b>'});
  const tree = await page.settle();
  assert.ok(nodes(tree).some(n => n.tag === 'p' && text(n) === '<b>Pay rent</b>'));
  assert.equal(text(alerts(tree)[0]), 'no such notice');
  assert.ok(buttons(tree).some(b => text(b) === 'Retry'));
  page.unmount();
  const calls = [];
  const bad = card(async path => calls.push(path), {notice_id: '../profiles', text: 'Still readable'});
  assert.ok(nodes(await bad.settle()).some(n => text(n) === 'Still readable'));
  assert.equal(calls.length, 0);
  bad.unmount();
});

test('notice card of a forgotten notice takes down the text it was posted with', async () => {
  const page = card(async () => ({status: 'sent', forgotten: true, text: '', actions: [], note: 'This notice was forgotten.'}),
    {notice_id: 'notice-abc', text: 'Secretword'});
  const tree = await page.settle();
  assert.ok(!nodes(tree).some(n => text(n).includes('Secretword') || text(n).startsWith('Loading')));
  assert.ok(nodes(tree).some(n => text(n) === 'This notice was forgotten.'));
  assert.equal(buttons(tree).length, 0);
  page.unmount();
});

test('the built Desktop bundle claims the muse-notice directive and the dashboard bundle does not', () => {
  assert.ok(read('../desktop/plugin.js').includes("name:'muse-notice'"));
  assert.ok(!read('../dashboard/dist/index.js').includes('muse-notice'));
});

test('notice card shows its attribute text before the GET answers', async () => {
  const page = card(() => new Promise(() => {}), {notice_id: 'notice-abc', text: 'At once'});
  assert.ok(nodes(await page.settle()).some(n => text(n) === 'At once'));
  page.unmount();
});

test('an unconfirmed card looks again a bounded number of times', async () => {
  const real = globalThis.setTimeout, timers = [];
  globalThis.setTimeout = (fn, ms) => ms === 3000 ? timers.push(fn) : real(fn, ms);
  try {
    let calls = 0;
    const page = card(async () => { calls++; return {status: 'unknown', text: 'T', actions: []}; });
    await page.settle();
    for (let i = 0; i < 10 && timers.length; i++) {
      timers.shift()();
      await new Promise(resolve => real(resolve, 0));
      page.rerender();
      await page.settle();
    }
    assert.equal(calls, 4);
    page.unmount();
  } finally {
    globalThis.setTimeout = real;
  }
});

test('the card styles are added to the document once, however many cards are drawn', async () => {
  const added = [];
  globalThis.document = {getElementById: id => added.find(e => e.id === id) || null,
    createElement: () => ({}), head: {appendChild: e => added.push(e)}};
  try {
    for (let i = 0; i < 2; i++) {
      const page = card(async () => ({status: 'sent', text: 'T', actions: []}));
      const tree = await page.settle();
      assert.ok(!nodes(tree).some(n => n.tag === 'style'));
      page.unmount();
    }
    assert.equal(added.length, 1);
    assert.ok(added[0].textContent.includes('.muse-notice-card'));
  } finally {
    delete globalThis.document;
  }
});

test('notice card with offers: labels as buttons, a press posts the label, the confirmation lines show, and the card fills its width on a narrow card', async () => {
  const calls = [];
  let state = {status: 'sent', text: 'Evening check-in', note: null, offers: true,
    actions: [{label: 'Move to 7:45 AM', body: {choice: 'Move to 7:45 AM'}}, {label: 'Remind me tomorrow 6 PM', body: {choice: 'Remind me tomorrow 6 PM'}}, {label: 'Not now', body: {choice: 'Not now'}}]};
  const request = async (path, scope, options) => {
    calls.push([path, options?.method, options?.body]);
    if (!options) return state;
    state = {...state, note: 'Reminder set for tomorrow 6 PM.\nMoved to tomorrow 7:45 AM.', actions: []};
    return {result: 'recorded'};
  };
  const page = card(request);
  let tree = await page.settle();
  assert.deepEqual(buttons(tree).map(text), ['Move to 7:45 AM', 'Remind me tomorrow 6 PM', 'Not now']);
  assert.equal(nodes(tree).find(n => n.props.className === 'muse-idea-actions muse-offers').tag, 'div');
  await click(tree, 'Remind me tomorrow 6 PM');
  page.rerender();
  tree = await page.settle();
  assert.deepEqual(calls[1], ['/notices/notice-abc/answer', 'POST', {choice: 'Remind me tomorrow 6 PM'}]);
  assert.equal(buttons(tree).length, 0);
  assert.ok(nodes(tree).some(n => n.tag === 'p' && text(n) === 'Reminder set for tomorrow 6 PM.\nMoved to tomorrow 7:45 AM.'));
  page.unmount();
  const added = [];
  globalThis.document = {getElementById: id => added.find(e => e.id === id) || null, createElement: () => ({}), head: {appendChild: e => added.push(e)}};
  try {
    const again = card(async () => ({status: 'sent', text: 'T', actions: []}));
    await again.settle();
    const css = added[0].textContent;  // 1.0.28: a grid that follows the card's own width, not the window's
    assert.ok(css.includes('.muse-root.muse-notice-card:has(.muse-offers){container-type:inline-size}'));  // only cards with buttons, so other cards keep their own width
    assert.ok(css.includes('@container (max-width:360px){.muse-notice-card .muse-offers{grid-template-columns:minmax(0,1fr)}}'));
    assert.ok(css.includes('.muse-notice-card .muse-offers>.muse-btn:last-child:nth-child(odd){grid-column:1/-1}'));
    assert.ok(!css.includes('@media (max-width:360px)'));
    again.unmount();
  } finally {
    delete globalThis.document;
  }
});

test('notice card: after a tap focus moves to the first button left, else to the status line', async () => {
  let state = {status: 'sent', text: 'Learned', offers: true, actions: [{label: 'Not quite: Rent monthly', body: {choice: 'Not quite: Rent monthly'}}, {label: 'All right', body: {choice: 'All right'}}]};
  const request = async (path, scope, options) => {
    if (!options) return state;
    state = {...state, actions: options.body.choice === 'All right' ? [] : [state.actions[1]]};
    return {result: 'recorded'};
  };
  const page = card(request);
  let tree = await page.settle();
  const focused = [];
  const fake = label => ({focus: () => focused.push(label)});
  const wire = () => {
    nodes(tree).find(n => n.props.role === 'group').props.ref.current = {querySelector: () => (state.actions.length ? fake('first button') : null)};
    nodes(tree).find(n => n.props.role === 'status').props.ref.current = fake('status line');
  };
  wire();
  await click(tree, 'Not quite: Rent monthly');
  page.rerender(); tree = await page.settle();
  assert.deepEqual(focused, ['first button']);
  wire();
  await click(tree, 'All right');
  page.rerender(); tree = await page.settle();
  assert.deepEqual(focused, ['first button', 'status line']);
  page.unmount();
});

test('Open loops: the card lists them and Done, Snooze, Edit, Reopen and a confirmed Forget POST to /loops', async () => {
  const calls = [];
  let row = {id: 'loop-1', state: 'open', kind: 'waiting_on', what: 'draft contract', counterparty: 'Bob', due_at: null};
  const request = async (path, scope, options) => {
    if (options) { calls.push({path, options}); if (options.body?.state) row = {...row, state: options.body.state}; return {result: 'updated'}; }
    if (path === '/settings') return settingsWrites(['preferences']);
    if (path.startsWith('/loops')) return {items: [row], total: 1, next_cursor: null, complete: true};
    return api()(path);
  };
  const page = mount(request, null);
  await page.settle();
  let tree = await goTo(page, 'Open loops');
  const item = () => rowWith(tree, 'Open loops', row.what);
  assert.match(text(item()), /waiting on · Bob/);
  await click(item(), 'Done');
  tree = await page.settle();
  await click(item(), 'Reopen');
  tree = await page.settle();
  await click(item(), 'Snooze 1 week');
  tree = await page.settle();
  await click(item(), 'Edit');
  tree = await page.settle();
  for (const label of ['Save new wording for draft contract', 'Cancel editing draft contract'])
    assert.ok(nodes(item()).some(n => n.props?.['aria-label'] === label), label);
  await click(item(), 'Save');
  tree = await page.settle();
  await click(item(), 'Forget');
  tree = await page.settle();
  await click(item(), 'Confirm forget');
  await page.settle();
  assert.deepEqual(calls.map(c => c.path), ['/loops/loop-1', '/loops/loop-1', '/loops/loop-1', '/loops/loop-1', '/loops/loop-1/forget']);
  assert.deepEqual(calls[0].options.body, {state: 'resolved'});
  assert.deepEqual(calls[1].options.body, {state: 'open'});
  assert.ok(calls[2].options.body.snooze_until > Date.now() / 1000 + 6 * 86400);
  assert.deepEqual(calls[3].options.body, {what: 'draft contract'});
  page.unmount();
});

test('Start cards: a notice row shows what Start would do, Hide and Undo POST to the card route, and Start stays in chat', async () => {
  const calls = [];
  const row = {id: 'notice-1', state: 'sent', kind: 'tell', priority: 'ordinary', topic: 'lease', category: 'patrol', rateable: true,
    rating: null, sent_at: 1700000000, title: 'Lease renewal', text: 'The lease ends soon.',
    card: {state: 'ready', prompt: 'Draft a reply to the landlord', undo: false}};
  const request = async (path, scope, options) => {
    if (path === '/settings') return settingsWrites(['preferences']);
    if (path.endsWith('/card')) {
      calls.push({path, options});
      return {result: 'ok', id: row.id, state: options.body.action === 'hide' ? 'hidden' : 'ready'};
    }
    if (path.startsWith('/notices')) return {items: [row], total: 1, next_cursor: null, complete: true};
    if (path.startsWith('/commitments')) return {items: [], total: 0, next_cursor: null, complete: true};
    return api()(path);
  };
  const page = mount(request, null);
  let tree = await page.settle();
  await click(tree, 'Manage');
  tree = await page.settle();
  const item = () => rowWith(tree, 'Recent notices', 'Lease renewal');
  const labelled = label => nodes(item()).find(n => n.props['aria-label'] === label);
  assert.match(text(item()), /Draft a reply to the landlord/);
  assert.match(text(item()), /reply "start" in chat/);
  assert.equal(buttonIn(item(), 'Start'), undefined);
  assert.ok(labelled('Hide card: Lease renewal'));
  await click(item(), 'Hide card');
  tree = await page.settle();
  assert.ok(labelled('Undo hiding card: Lease renewal'));
  await click(item(), 'Undo');
  tree = await page.settle();
  assert.ok(labelled('Hide card: Lease renewal'));
  assert.deepEqual(calls.map(c => c.path), ['/notices/notice-1/card', '/notices/notice-1/card']);
  assert.deepEqual(calls.map(c => c.options.body), [{action: 'hide'}, {action: 'undo'}]);
  page.unmount();
});


test('Draft cards: the row says send and edit happen in chat, offers Don\'t send and Undo, and never a Send button', async () => {
  const calls = [];
  const row = {id: 'notice-2', state: 'sent', kind: 'tell', priority: 'ordinary', topic: 'lease', category: 'patrol', rateable: true,
    rating: null, sent_at: 1700000000, title: 'Lease reply', text: 'Ana asked for the signed lease.',
    card: {state: 'ready', prompt: 'Reply draft', undo: false, draft: true}};
  const request = async (path, scope, options) => {
    if (path === '/settings') return settingsWrites(['preferences']);
    if (path.endsWith('/card')) {
      calls.push({path, options});
      return {result: 'ok', id: row.id, state: options.body.action === 'hide' ? 'hidden' : 'ready'};
    }
    if (path.startsWith('/notices')) return {items: [row], total: 1, next_cursor: null, complete: true};
    if (path.startsWith('/commitments')) return {items: [], total: 0, next_cursor: null, complete: true};
    return api()(path);
  };
  const page = mount(request, null);
  let tree = await page.settle();
  await click(tree, 'Manage');
  tree = await page.settle();
  const item = () => rowWith(tree, 'Recent notices', 'Lease reply');
  const labelled = label => nodes(item()).find(n => n.props['aria-label'] === label);
  assert.match(text(item()), /reply "send" in chat to send it as written/);
  assert.equal(buttonIn(item(), 'Send'), undefined);
  assert.equal(buttonIn(item(), 'Hide card'), undefined);
  assert.ok(labelled("Don't send: Lease reply"));
  await click(item(), "Don't send");
  tree = await page.settle();
  assert.ok(labelled('Undo hiding card: Lease reply'));
  assert.deepEqual(calls.map(c => c.options.body), [{action: 'hide'}]);
  page.unmount();
});


// -- Background job permissions card (the fence) ----------------------------------------------------
const fenceCatalog = {
  builtins: [{name: 'himalaya.account.list', command: 'himalaya account list'}, {name: 'reminders.status', command: 'remindctl status'},
    {name: 'mobile_location', kind: 'tool', command: 'mobile_location'}],
  jobs: ['intake', 'patrol', 'nightly', 'feed', 'weekly', 'ponder', 'research', 'recheck', 'edition', 'watch'],
  command_jobs: ['patrol', 'watch'], web_jobs: ['feed', 'patrol', 'research', 'watch'],
  rules: {name: '[a-z0-9_.-]{1,64}', word: '[A-Za-z0-9_@%+:,./-]{1,200}', flag: '--?[a-z0-9][a-z0-9-]*',
    interpreter: 'python[0-9.]*|node(js)?|perl|ruby|php|lua|deno|bun|tclsh|osascript|pwsh|powershell',
    shells: ['bash', 'env', 'sh', 'sudo'], denied: ['cat', 'curl'], bad_flags: ['c', 'o', 'output'], writes: ['delete', 'send', 'rm', 'trash'], kinds: ['none', 'number', 'text'],
    max_words: 8, max_args: 20, max_entries: 30, tool: '[A-Za-z0-9_.:-]{1,128}', tool_writes: ['create', 'delete', 'log', 'send', 'start'],
    families: ['memory', 'terminal', 'web']},
};
const fenceSchemas = {...deliverySchemas, fence: {type: 'boolean'}, fence_allow: {type: ['array', 'null']}, fence_jobs: {type: 'object'},
  fence_commands: {type: 'array'}, fence_tools: {type: 'array'}, fence_web_jobs: {type: 'array'}};
const fenceValues = {fence: true, fence_allow: null, fence_jobs: {}, fence_commands: [], fence_tools: [], fence_web_jobs: fenceCatalog.web_jobs};
async function fenceManage(put, values = {}, catalog = fenceCatalog) {
  const base = settingsFull({values: {...fenceValues, ...values}, fields: fenceSchemas, writes: Object.keys(fenceSchemas)});
  const initial = base.preferences;
  const request = async (path, scope, opts) => {
    if (path === '/preferences') return put(opts, initial);
    if (path === '/settings') return {...base, fence: catalog};
    return api()(path);
  };
  const page = mount(request, null);
  let tree = await page.settle();
  await click(tree, 'Manage');
  tree = await page.settle();
  return {page, tree, initial};
}
const checkbox = (tree, label) => {
  const box = nodes(tree).find(n => n.tag === 'input' && n.props.type === 'checkbox' && n.props['aria-label'] === label);
  assert.ok(box, 'checkbox ' + label);
  return box;
};
const fill = async (page, id, value) => {
  changeInput(inputById(await page.settle(), id) || nodes(await page.settle()).find(n => n.props.id === id), value);
  return page.settle();
};

test('Background job permissions: the card warns, lists built-ins and their jobs, and the web jobs', async () => {
  const {page, tree} = await fenceManage(async () => { throw new Error('no save yet'); });
  const card = manageCardByLabel(tree, 'Background job permissions');
  assert.ok(card, 'card');
  assert.match(text(nodes(card).find(n => n.props.id === 'muse-fence-warning')), /run unattended.*mail and the web/);
  assert.equal(card.props['aria-describedby'], 'muse-fence-warning');
  assert.equal(checkbox(tree, 'Allow himalaya account list').props.checked, true);
  assert.equal(checkbox(tree, 'remindctl status: patrol').props.checked, true);
  assert.equal(checkbox(tree, 'remindctl status: intake').props.checked, false);
  assert.equal(checkbox(tree, 'Jobs that may use the web: research').props.checked, true);
  assert.equal(checkbox(tree, 'Jobs that may use the web: intake').props.checked, false);
  assert.equal(buttons(tree).find(b => text(b) === 'Save permissions').props.disabled, true);
  assert.equal(nodes(tree).filter(n => n.props.id === 'muse-pref-fence_jobs').length, 0, 'no number field for the fence keys');
  page.unmount();
});

test('Background job permissions: switching a built-in off, moving its jobs and the web jobs save only what changed', async () => {
  const sent = [];
  const {page, tree: first} = await fenceManage(async (opts, initial) => {
    sent.push(opts.body);
    return {preferences: savedPrefs(initial, opts.body, 'r2')};
  });
  checkbox(first, 'Allow remindctl status').props.onChange({});
  let tree = await page.settle();
  checkbox(tree, 'himalaya account list: intake').props.onChange({});
  tree = await page.settle();
  checkbox(tree, 'himalaya account list: watch').props.onChange({});
  tree = await page.settle();
  checkbox(tree, 'Jobs that may use the web: patrol').props.onChange({});
  tree = await page.settle();
  assert.ok(nodes(tree).some(n => n.props.role === 'status' && text(n) === 'Unsaved permission changes'));
  await click(tree, 'Save permissions');
  tree = await page.settle();
  assert.deepEqual(sent, [{expected_revision: 'r1', fence_allow: ['himalaya.account.list', 'mobile_location'],
    fence_jobs: {'himalaya.account.list': ['intake', 'patrol']}, fence_web_jobs: ['feed', 'research', 'watch']}]);
  assert.equal(buttons(tree).find(b => text(b) === 'Save permissions').props.disabled, true, 'draft cleared after the save');
  page.unmount();
});

test('Background job permissions: an entry is checked on the page, errors are announced and nothing is sent', async () => {
  let puts = 0;
  const {page, tree: first} = await fenceManage(async () => { puts++; return {}; });
  await click(first, 'Add command');
  let tree = await page.settle();
  const tries = [
    [{'muse-fence-name': 'Bad Name', 'muse-fence-program': 'x'}, 'muse-fence-name'],
    [{'muse-fence-name': 'ok.name', 'muse-fence-program': '/bin/bash -c'}, 'muse-fence-program'],
    [{'muse-fence-program': 'mailtool inbox'}, 'muse-fence-program'],
    [{'muse-fence-program': '/usr/bin/CURL x'}, 'muse-fence-program'],
    [{'muse-fence-program': '/usr/local/bin/mailtool inbox trash'}, 'muse-fence-program'],
    [{'muse-fence-program': '/usr/local/bin/mailtool inbox delete'}, 'muse-fence-program'],
    [{'muse-fence-program': '/usr/bin/python3 /opt/x.py', 'muse-fence-flags': '--send none'}, 'muse-fence-flags'],
    [{'muse-fence-flags': '--Output text'}, 'muse-fence-flags'],
    [{'muse-fence-flags': '-c text'}, 'muse-fence-flags'],
    [{'muse-fence-flags': '--max float'}, 'muse-fence-flags'],
    [{'muse-fence-flags': '--max number', 'muse-fence-required': '--other'}, 'muse-fence-required'],
    [{'muse-fence-required': '', 'muse-fence-max': '21'}, 'muse-fence-max'],
    [{'muse-fence-name': 'reminders.status', 'muse-fence-max': '1'}, 'muse-fence-name'],
  ];
  for (const [values, id] of tries) {
    for (const [field, value] of Object.entries(values)) tree = await fill(page, field, value);
    await click(tree, 'Add to list');
    tree = await page.settle();
    const field = inputById(tree, id) || nodes(tree).find(n => n.props.id === id);
    assert.equal(field.props['aria-invalid'], true, id + ' flagged');
    assert.match(field.props['aria-describedby'], new RegExp(id + '-error'));
    const error = alerts(tree).find(n => n.props.id === id + '-error');
    assert.ok(error && text(error).length > 10, 'announced error for ' + id);
  }
  assert.equal(puts, 0);
  page.unmount();
});

test('Background job permissions: a valid entry is added, edited and removed in the draft, then saved in one PUT', async () => {
  const sent = [];
  const {page, tree: first} = await fenceManage(async (opts, initial) => {
    sent.push(opts.body);
    return {preferences: savedPrefs(initial, opts.body, 'r2')};
  });
  await click(first, 'Add command');
  let tree = await page.settle();
  for (const [id, value] of [['muse-fence-name', 'mail.count'], ['muse-fence-program', '/usr/local/bin/mailtool inbox count'],
    ['muse-fence-max', '1'], ['muse-fence-flags', '--limit number\n--account text'], ['muse-fence-required', '--account']])
    tree = await fill(page, id, value);
  checkbox(tree, 'Jobs for mail.count: watch').props.onChange({});
  tree = await page.settle();
  await click(tree, 'Add to list');
  tree = await page.settle();
  assert.equal(alerts(tree).length, 0);
  const row = rowWith(tree, 'Background job permissions', 'mail.count');
  assert.ok(row && /\/usr\/local\/bin\/mailtool inbox count/.test(text(row)) && /patrol/.test(text(row)) && !/watch/.test(text(row)));
  await click(tree, 'Edit mail.count');
  tree = await page.settle();
  assert.equal(inputById(tree, 'muse-fence-program').props.value, '/usr/local/bin/mailtool inbox count');
  assert.equal(nodes(tree).find(n => n.props.id === 'muse-fence-flags').props.value, '--limit number\n--account text');
  tree = await fill(page, 'muse-fence-max', '2');
  await click(tree, 'Update entry');
  tree = await page.settle();
  await click(tree, 'Save permissions');
  await page.settle();
  assert.deepEqual(sent, [{expected_revision: 'r1', fence_commands: [{name: 'mail.count', program: ['/usr/local/bin/mailtool', 'inbox', 'count'],
    min_args: 0, max_args: 2, flags: {'--limit': 'number', '--account': 'text'}, required_flags: ['--account'], jobs: ['patrol'], enabled: true}]}]);
  tree = await page.settle();
  assert.ok(nodes(tree).some(n => n.props.role === 'status' && /Saved\. These commands and tools run unattended.*nobody watching.*Chat can only narrow/.test(text(n))), 'save says the commands run unattended');
  page.unmount();
});

test('Background job permissions: a server refusal is shown as an alert and the draft stays', async () => {
  const entry = {name: 'mail.count', program: ['/usr/local/bin/mailtool', 'inbox', 'count'], min_args: 0, max_args: 1, flags: {}, required_flags: [], jobs: ['patrol'], enabled: true};
  const {page, tree: first} = await fenceManage(async () => {
    throw Object.assign(new Error('fence_commands[0].program has the write verb'), {status: 400, body: {detail: {code: 'invalid_argument', message: 'fence_commands[0].program has the write verb', field: 'fence_commands[0].program'}}});
  }, {fence_commands: [entry]});
  await click(first, 'Remove mail.count');
  let tree = await page.settle();
  assert.match(text(manageCardByLabel(tree, 'Background job permissions')), /No commands added/);
  await click(tree, 'Save permissions');
  tree = await page.settle();
  assert.ok(alerts(tree).some(n => /Could not save settings/.test(text(n))), 'server error announced');
  assert.equal(buttons(tree).find(b => text(b) === 'Save permissions').props.disabled, false, 'the draft is kept');
  page.unmount();
});

test('Background job permissions: the switch turns the fence off with a warning, phone tools are listed, and a read tool is checked, added and saved', async () => {
  const sent = [];
  const {page, tree: first} = await fenceManage(async (opts, initial) => {
    sent.push(opts.body);
    return {preferences: savedPrefs(initial, opts.body, 'r2')};
  });
  assert.equal(checkbox(first, 'Allow mobile_location').props.checked, true);
  assert.ok(rowWith(first, 'Background job permissions', 'mobile_location'), 'phone tool listed');
  assert.equal(nodes(first).filter(n => n.props.id === 'muse-pref-fence').length, 0, 'the switch is not a delivery field');
  checkbox(first, 'Keep background jobs read-only').props.onChange({});
  let tree = await page.settle();
  assert.ok(alerts(tree).some(n => n.props.id === 'muse-fence-off' && /every tool/.test(text(n))), 'off warning announced');
  await click(tree, 'Add read tool');
  tree = await page.settle();
  for (const [name, why] of [['mcp_notes_delete', /write word "delete"/], ['terminal', /terminal tool/], ['a b', /1-128/], ['mobile_location', /already/]]) {
    tree = await fill(page, 'muse-fence-tool', name);
    await click(tree, 'Add tool');
    tree = await page.settle();
    const input = inputById(tree, 'muse-fence-tool');
    assert.equal(input.props['aria-invalid'], true, name);
    assert.ok(alerts(tree).some(n => n.props.id === 'muse-fence-tool-error' && why.test(text(n))), name);
  }
  tree = await fill(page, 'muse-fence-tool', 'mcp_notes_search');
  checkbox(tree, 'Jobs for mcp_notes_search: watch').props.onChange({});
  tree = await page.settle();
  await click(tree, 'Add tool');
  tree = await page.settle();
  assert.ok(rowWith(tree, 'Background job permissions', 'mcp_notes_search'));
  await click(tree, 'Save permissions');
  tree = await page.settle();
  assert.deepEqual(sent, [{expected_revision: 'r1', fence: false, fence_tools: [{name: 'mcp_notes_search', jobs: ['patrol']}]}]);
  assert.ok(nodes(tree).some(n => n.props.role === 'status' && /Saved\. These commands and tools run unattended/.test(text(n))), 'save warning');
  page.unmount();
});

test('Background job permissions: a domain-word tool warns before saving, required args are saved, and Refused recently pre-fills the form without saving', async () => {
  const sent = [];
  const catalog = {...fenceCatalog, rules: {...fenceCatalog.rules, domain: ['messages', 'todo'], read_words: ['list', 'get'], domain_writes: ['respond', 'done'], max_tool_args: 5},
    refused: [{name: 'hq_messages_list', count: 3}, {name: 'conduit_status', count: 1}]};
  const {page, tree: first} = await fenceManage(async (opts, initial) => {
    sent.push(opts.body);
    return {preferences: savedPrefs(initial, opts.body, 'r2')};
  }, {}, catalog);
  const list = nodes(first).find(n => n.props['aria-label'] === 'Refused recently');
  assert.ok(list, 'the list is shown');
  assert.match(text(list), /hq_messages_list.*refused 3 times/);
  assert.match(text(list), /conduit_status.*refused 1 time(?!s)/);
  await click(first, 'Allow hq_messages_list as read tool');
  let tree = await page.settle();
  assert.equal(inputById(tree, 'muse-fence-tool').props.value, 'hq_messages_list', 'the form is pre-filled');
  assert.deepEqual(sent, [], 'nothing is saved by the button');
  assert.ok(nodes(tree).some(n => n.props.id === 'muse-fence-tool-warning' && /mentions messages\. Only allow it if it only reads\./.test(text(n))), 'warning shown');
  for (const [args, why] of [['n 1e999', /finite/], ['n 9007199254740993', /at most 9007199254740991/]]) {
    tree = await fill(page, 'muse-fence-tool-args', args);
    await click(tree, 'Add tool');
    tree = await page.settle();
    assert.ok(alerts(tree).some(n => n.props.id === 'muse-fence-tool-error' && why.test(text(n))), args);
  }
  tree = await fill(page, 'muse-fence-tool-args', 'notify_when_ready maybe');
  await click(tree, 'Add tool');
  tree = await page.settle();
  assert.ok(alerts(tree).some(n => n.props.id === 'muse-fence-tool-error' && /argument name, then its required value/.test(text(n))), 'bad args refused');
  for (const [name, why] of [['hq_messages_respond', /mentions messages must be a read.*"respond" is one/], ['todo_status_done', /"done" is one/], ['messages_x', /must be a read/]]) {
    tree = await fill(page, 'muse-fence-tool', name);
    await click(tree, 'Add tool');
    tree = await page.settle();
    assert.ok(alerts(tree).some(n => n.props.id === 'muse-fence-tool-error' && why.test(text(n))), name);
  }
  tree = await fill(page, 'muse-fence-tool', 'hq_messages_list');
  tree = await fill(page, 'muse-fence-tool-args', 'notify_when_ready false\ndevice "main"');
  await click(tree, 'Add tool');
  tree = await page.settle();
  assert.ok(rowWith(tree, 'Background job permissions', 'requires notify_when_ready=false, device="main"'));
  assert.ok(!nodes(tree).some(n => n.props['aria-label'] === 'Allow hq_messages_list as read tool'), 'an added tool leaves the list');
  await click(tree, 'Save permissions');
  tree = await page.settle();
  assert.deepEqual(sent, [{expected_revision: 'r1', fence_tools: [{name: 'hq_messages_list', jobs: ['patrol', 'watch'],
    args: {notify_when_ready: false, device: 'main'}}]}]);
  page.unmount();
});

test('warn and danger badges draw their text in the tone colour on a tint of it, never a fill the text can vanish into', () => {
  const css = readFileSync(new URL('../ui/page.js', import.meta.url), 'utf8');
  for (const tone of ['warn', 'danger']) {
    const rule = css.match(new RegExp('\\.muse-badge\\.' + tone + '\\{([^}]*)\\}'))[1];
    assert.match(rule, new RegExp('(^|;)color:var\\(--muse-' + (tone === 'warn' ? 'warn' : 'danger') + '\\)'));
    assert.match(rule, /background:color-mix\(in srgb,currentColor \d+%,transparent\)/);
    assert.doesNotMatch(rule, /accent-fg/);
  }
});

test('Background job permissions: names break only at separators, job lists wrap with each box in its own label, rows stack', async () => {
  const catalog = {...fenceCatalog, builtins: [...fenceCatalog.builtins, {name: 'mobile_request_result', kind: 'tool', command: 'mobile_request_result'}]};
  const {page, tree} = await fenceManage(async () => { throw new Error('no save yet'); }, {}, catalog);
  const code = nodes(rowWith(tree, 'Background job permissions', 'mobile_request_result')).find(n => n.tag === 'code');
  // Each piece between break opportunities ends at a separator, so no break falls inside a word.
  const pieces = [], cur = [''];
  for (const c of code.children) if (typeof c === 'string') cur[0] += c; else { assert.equal(c.tag, 'wbr'); pieces.push(cur[0]); cur[0] = ''; }
  pieces.push(cur[0]);
  assert.deepEqual(pieces, ['mobile_', 'request_', 'result']);
  const spaced = nodes(rowWith(tree, 'Background job permissions', 'himalaya account list')).find(n => n.tag === 'code');
  assert.deepEqual(spaced.children, ['himalaya account list'], 'spaces already break; no extra opportunities');
  const flag = h => nodes(h).find(n => n.tag === 'code');
  const catalog2 = {...catalog, builtins: [...catalog.builtins, {name: 'himalaya.message.read', command: 'himalaya message read --preview'}]};
  const {page: page2, tree: tree2} = await fenceManage(async () => { throw new Error('no save yet'); }, {}, catalog2);
  assert.deepEqual(flag(rowWith(tree2, 'Background job permissions', '--preview')).children, ['himalaya message read --preview'], 'no break inside a flag\'s dashes');
  page2.unmount();
  for (const id of ['muse-fence-bj-mobile_request_result', 'muse-fence-web']) {
    const set = nodes(tree).find(n => n.props.id === id);
    assert.equal(set.tag, 'fieldset');
    assert.equal(set.props.className, 'muse-fieldset');
    const labels = set.children.filter(n => n && n.tag === 'label');
    assert.equal(labels.length, catalog.jobs.length);
    for (const l of labels) assert.equal(l.children.filter(c => c && c.tag === 'input' && c.props.type === 'checkbox').length, 1, 'one checkbox per label');
  }
  const css = readFileSync(new URL('../ui/page.js', import.meta.url), 'utf8');
  const rule = sel => css.match(new RegExp('\\n' + sel.replace(/[.[\]=]/g, '\\$&') + '\\{([^}]*)\\}'))[1];
  assert.match(rule('.muse-fieldset'), /display:flex;flex-wrap:wrap;gap:[^;]+;min-width:0/);
  assert.match(rule('.muse-fieldset .muse-check'), /white-space:nowrap/);
  assert.match(rule('.muse-fence .muse-row'), /display:block/, 'name above its Jobs details, no narrow column');
  assert.match(rule('.muse-fence code,.muse-fence strong,.muse-fieldset legend'), /overflow-wrap:break-word;word-break:normal/);
  page.unmount();
});

test('Calendar sheets centre themselves on desktop under a host *{margin:0} reset; the phone bottom sheet keeps its own margin', () => {
  const css = readFileSync(new URL('../ui/page.js', import.meta.url), 'utf8');
  const desktop = css.match(/\n\.muse-cal-dlg\{([^}]*)\}/)[1];
  assert.match(desktop, /(^|;)margin:auto(;|$)/);
  assert.match(desktop, /(^|;)inset:0(;|$)/);
  assert.match(desktop, /(^|;)position:fixed(;|$)/);
  const phone = css.match(/@media \(max-width:600px\)\{\.muse-cal-dlg,\.muse-cal-dlg\.wide\{([^}]*)\}\}/);
  assert.ok(phone && phone.index > css.indexOf(desktop), 'phone rule comes after the desktop rule so it wins');
  assert.match(phone[1], /(^|;)margin:auto 0 0(;|$)/);
  assert.equal((css.match(/h\('dialog'/g) || []).length, 1, 'any new <dialog> needs the same explicit centring');
});

test('Calendar form: fields and controls shrink to their column, so a wide WebKit date input never runs into its neighbour', () => {
  const css = readFileSync(new URL('../ui/page.js', import.meta.url), 'utf8');
  const rule = sel => css.match(new RegExp('\\n' + sel.replace(/[.]/g, '\\$&') + '\\{([^}]*)\\}'))[1];
  assert.match(rule('.muse-cal-form'), /grid-template-columns:repeat\(2,minmax\(0,1fr\)\)/);
  assert.match(rule('.muse-cal-form .muse-field'), /grid-template-columns:minmax\(0,1fr\)/, 'the field\'s own grid column must not grow to the date input\'s intrinsic width');
  assert.match(rule('.muse-cal-form .muse-field'), /(^|;)min-width:0(;|$)/);
  const ctl = rule('.muse-cal-form .muse-input,.muse-cal-form .muse-select');
  for (const d of ['width:100%', 'min-width:0', 'box-sizing:border-box']) assert.match(ctl, new RegExp('(^|;)' + d + '(;|$)'));
});

test('primary buttons carry an explicit text colour and fill, each with a fallback that contrasts with the other', () => {
  const css = readFileSync(new URL('../ui/page.js', import.meta.url), 'utf8');
  const rule = css.match(/\n\.muse-btn\.primary\{([^}]*)\}/)[1];
  assert.match(rule, /--muse-fill:var\(--color-primary,var\(--dt-primary,CanvasText\)\)/);
  assert.match(rule, /background:var\(--muse-fill\)/);
  assert.match(rule, /(^|;)color:var\(--color-primary-foreground,var\(--dt-primary-foreground,Canvas\)\)/);
  assert.doesNotMatch(rule, /currentColor/, 'a currentColor fill equals the text colour on the button itself');
  assert.match(css, /\.muse-btn\.primary:hover:not\(:disabled\)\{background:var\(--muse-fill\)/);
});

// -- v0.7 scaffold: the Proactive features card ------------------------------------------------
const FEATURES = ['meeting_prep', 'meeting_capture', 'reply_debt', 'runway', 'drafts'];
const featureData = (values = {}, writes = ['brief', ...FEATURES], revision = 'r1') => {
  const fields = {brief: {type: 'boolean'}, ...Object.fromEntries(FEATURES.map(f => [f, {type: 'boolean'}]))};
  const defaults = {brief: false, ...Object.fromEntries(FEATURES.map(f => [f, false]))};
  return {profile: 'p', capabilities: {writes},
    preferences: {revision, values: {...defaults, ...values}, defaults, fields, parseable: true, valid: true}};
};
const featureSwitches = tree => nodes(tree).filter(n => n.tag === 'input' && n.props.role === 'switch' && String(n.props.id).startsWith('muse-feature-'));

test('Proactive features card shows five labelled, described switches that reflect only a strict true', async () => {
  const request = async path => path === '/settings' ? featureData({meeting_prep: true, runway: 'yes'}) : api()(path);
  const page = mount(request, null);
  let tree = await page.settle();
  await click(tree, 'Manage');
  tree = await page.settle();
  const card = manageCardByLabel(tree, 'Proactive features');
  assert.ok(card, 'the card is rendered');
  assert.match(text(card), /Proactive features/);
  const inputs = featureSwitches(tree);
  assert.deepEqual(inputs.map(i => i.props.id), FEATURES.map(f => 'muse-feature-' + f));
  assert.deepEqual(inputs.map(i => i.props.checked), [true, false, false, false, false]);
  for (const input of inputs) {
    const desc = nodes(tree).find(n => n.props.id === input.props['aria-describedby']);
    assert.ok(desc && text(desc).length > 20, 'each switch is described');
  }
  assert.equal(switchInput(tree).props.id, 'muse-brief', 'the Daily brief switch still comes first');
  page.unmount();
});

test('Toggling a proactive feature PUTs only that field with the shared revision and advances it', async () => {
  const calls = [];
  const request = async (path, scope, options) => {
    calls.push({path, options});
    if (path === '/settings') return featureData();
    if (path === '/preferences') {
      const {expected_revision, ...rest} = options.body;
      return {preferences: {...featureData(rest, undefined, 'r2').preferences}};
    }
    return api()(path);
  };
  const page = mount(request, null);
  let tree = await page.settle();
  await click(tree, 'Manage');
  tree = await page.settle();
  featureSwitches(tree).find(i => i.props.id === 'muse-feature-drafts').props.onChange({target: {checked: true}});
  tree = await page.settle();
  const puts = calls.filter(c => c.path === '/preferences');
  assert.equal(puts.length, 1);
  assert.deepEqual(puts[0].options, {method: 'PUT', body: {expected_revision: 'r1', drafts: true}});
  assert.equal(featureSwitches(tree).find(i => i.props.id === 'muse-feature-drafts').props.checked, true);
  assert.equal(featureSwitches(tree).find(i => i.props.id === 'muse-feature-runway').props.checked, false);
  assert.equal(manageCardByLabel(tree, 'Proactive delivery'), undefined, 'a switch is not a delivery field');
  page.unmount();
});

// 1.0.7: Subscriptions and Spot subscriptions in email are switches here; discovery is greyed while Subscriptions is off.
test('Subscriptions switches: both save right away; Spot subscriptions in email is disabled with a note while Subscriptions is off', async () => {
  const SUBS = ['subscriptions', 'subscription_discovery'];
  const data = (values, revision) => {
    const d = featureData({subscriptions: true, subscription_discovery: true, ...values}, ['brief', ...FEATURES, ...SUBS], revision);
    for (const f of SUBS) d.preferences.fields[f] = {type: 'boolean'};
    return d;
  };
  const puts = [];
  let current = data({}, 'r1');
  const request = async (path, scope, options) => {
    if (path === '/settings') return current;
    if (path === '/preferences') { puts.push(options.body); const {expected_revision, ...rest} = options.body; current = data({...current.preferences.values, ...rest}, 'r' + (puts.length + 1)); return {preferences: current.preferences}; }
    return api()(path);
  };
  const page = mount(request, null);
  let tree = await page.settle();
  await click(tree, 'Manage');
  tree = await page.settle();
  const sw = id => featureSwitches(tree).find(i => i.props.id === 'muse-feature-' + id);
  const label = id => text(nodes(tree).find(n => n.tag === 'label' && nodes(n).includes(sw(id))));
  assert.match(label('subscriptions'), /^Subscriptions.*reminds you before renewals/);
  assert.match(label('subscription_discovery'), /^Spot subscriptions in email.*price for you to confirm/);
  assert.equal(sw('subscription_discovery').props.disabled, false);
  sw('subscriptions').props.onChange({target: {checked: false}});
  tree = await page.settle();
  assert.deepEqual(puts, [{expected_revision: 'r1', subscriptions: false}], 'saved right away, alone');
  assert.equal(sw('subscription_discovery').props.disabled, true, 'greyed while Subscriptions is off');
  const note = nodes(tree).find(n => n.props.id === 'muse-feature-subscription_discovery-off');
  assert.equal(text(note), 'Turn on Subscriptions to use this.');
  assert.ok(sw('subscription_discovery').props['aria-describedby'].split(' ').includes(note.props.id), 'the note is announced with the switch');
  sw('subscriptions').props.onChange({target: {checked: true}});
  tree = await page.settle();
  assert.equal(sw('subscription_discovery').props.disabled, false);
  sw('subscription_discovery').props.onChange({target: {checked: false}});
  tree = await page.settle();
  assert.deepEqual(puts.at(-1), {expected_revision: 'r3', subscription_discovery: false});
  page.unmount();
});

// 1.0.20: Learn your routines is one switch, on by default, saved right away.
test('Learn your routines switch saves right away and shows its description', async () => {
  const data = (values, revision) => {
    const d = featureData({routines: true, ...values}, ['brief', ...FEATURES, 'routines'], revision);
    d.preferences.fields.routines = {type: 'boolean'};
    return d;
  };
  const puts = [];
  let current = data({}, 'r1');
  const request = async (path, scope, options) => {
    if (path === '/settings') return current;
    if (path === '/preferences') { puts.push(options.body); const {expected_revision, ...rest} = options.body; current = data({...current.preferences.values, ...rest}, 'r2'); return {preferences: current.preferences}; }
    return api()(path);
  };
  const page = mount(request, null);
  let tree = await page.settle();
  await click(tree, 'Manage');
  tree = await page.settle();
  const sw = featureSwitches(tree).find(i => i.props.id === 'muse-feature-routines');
  assert.equal(sw.props.checked, true, 'on by default');
  assert.match(text(nodes(tree).find(n => n.tag === 'label' && nodes(n).includes(sw))), /^Learn your routines.*repeat a reminder/);
  sw.props.onChange({target: {checked: false}});
  tree = await page.settle();
  assert.deepEqual(puts, [{expected_revision: 'r1', routines: false}]);
  page.unmount();
});

test('Proactive features card lists only the switches the server lets the page write, and none without writes', async () => {
  for (const [writes, expected] of [[['brief', 'runway'], ['muse-feature-runway']], [['brief'], []], [['start_hour'], []]]) {
    const request = async path => path === '/settings' ? featureData({}, writes) : api()(path);
    const page = mount(request, null);
    let tree = await page.settle();
    await click(tree, 'Manage');
    tree = await page.settle();
    assert.deepEqual(featureSwitches(tree).map(i => i.props.id), expected);
    assert.equal(Boolean(manageCardByLabel(tree, 'Proactive features')), expected.length > 0);
    page.unmount();
  }
});

test('Commitments show the repeat rule and a short prepare line; a plain row is unchanged; Edit opens a labelled form that POSTs only the changed fields', async () => {
  const due = 1700003600;
  const plain = {id: 'commit-1', what: 'Pay the rent', kind: 'reminder', state: 'open', due_at: due, created: 1699900000, reminded_at: null};
  const series = {id: 'commit-s', what: 'Start the Python plan', kind: 'reminder', state: 'open', due_at: due, created: 1699900000, reminded_at: null,
    prepare: 'Send the first unchecked task with its video link. ' + 'x'.repeat(120), output: 'file', occurrences: 2,
    repeat: {every: 'week', weekday: 0, day: 13, at: '09:00'}};
  const rules = [['day', {}, 'every day 7:30'], ['weekdays', {}, 'every weekday 7:30'], ['month', {day: 31}, 'every month on day 31 7:30'],
    ['days', {n: 3}, 'every 3 days 7:30']].map(([every, extra, words], i) =>
    ({row: {id: 'commit-r' + i, what: 'Rule ' + every, kind: 'reminder', state: 'open', due_at: due, created: 1, reminded_at: null,
      repeat: {every, weekday: 2, day: 13, at: '07:30', ...extra}}, words}));
  const calls = [];
  let fail = null;
  const request = async (path, scope, options) => {
    calls.push({path, options});
    if (path === '/settings') return settingsWrites(['preferences']);
    if (path.startsWith('/notices')) return {items: [], total: 0, next_cursor: null, complete: true};
    if (path.startsWith('/commitments') && options) {
      if (fail) { const e = fail; fail = null; throw e; }
      return {result: 'updated', id: decodeURIComponent(path.split('/')[2]), state: 'open'};
    }
    if (path.startsWith('/commitments')) return {items: [plain, series, ...rules.map(r => r.row)], total: 6, next_cursor: null, complete: true};
    return api()(path);
  };
  const page = mount(request, null);
  let tree = await page.settle();
  tree = await goTo(page, 'Commitments');
  const row = needle => rowWith(tree, 'Commitments', needle);
  const plainText = text(row('Pay the rent'));
  assert.equal(/every|Prepare:/.test(plainText), false, 'a plain row shows no repeat or prepare text');
  assert.deepEqual(buttons(row('Pay the rent')).map(text), ['Done', 'Drop', 'Forget'], 'a plain row keeps its v0.7 buttons');
  const seriesText = text(row('Start the Python plan'));
  assert.ok(seriesText.includes('every Monday 9:00'), seriesText);
  assert.match(seriesText, /Prepare: Send the first unchecked task with its video link\. x+…/);
  assert.equal(seriesText.match(/Prepare: [^…]*…/)[0].length, 'Prepare: '.length + 120, 'the prepare line is clipped to 120 characters');
  for (const r of rules) assert.ok(text(row('Rule ' + r.row.repeat.every)).includes(r.words), r.words);

  const details = () => nodes(row('Start the Python plan')).find(n => n.tag === 'details');
  const summary = nodes(details()).find(n => n.tag === 'summary');
  assert.equal(summary.props['aria-label'], 'Edit: Start the Python plan');
  assert.equal(text(summary), 'Edit');
  assert.equal(details().props.open, false);
  details().props.onToggle({target: {open: true}});
  tree = await page.settle();
  assert.equal(details().props.open, true);
  const form = () => nodes(row('Start the Python plan')).find(n => n.props.role === 'group' && n.props['aria-label'] === 'Edit Start the Python plan');
  assert.ok(form());
  const control = f => nodes(form()).find(n => n.props.id === 'muse-commit-commit-s-' + f);
  const labelFor = f => nodes(form()).find(n => n.tag === 'label' && n.props.htmlFor === 'muse-commit-commit-s-' + f);
  for (const [f, label] of [['what', 'What'], ['due', 'Due'], ['repeat', 'Repeat'], ['prepare', 'Prepare'], ['output', 'Output']])
    assert.equal(text(labelFor(f)), label, 'labelled ' + f);
  assert.equal(control('due').props.type, 'datetime-local');
  assert.equal(control('repeat').props.value, 'week');
  assert.deepEqual(nodes(control('repeat')).filter(n => n.tag === 'option').map(n => n.props.value), ['none', 'day', 'weekdays', 'week', 'month', 'days', 'spaced']);
  assert.equal(control('prepare').props.value, series.prepare);
  assert.equal(control('prepare').props.maxLength, 500);
  assert.equal(control('output').props.value, 'file');
  assert.equal(control('every_days'), undefined, 'every_days shows only for Every N days');
  let focused = false;
  control('what').props.ref({focus: () => { focused = true; }});
  assert.equal(focused, true, 'focus moves into the form');
  const save = () => buttonIn(form(), 'Save changes to Start the Python plan');
  assert.equal(save().props.disabled, true, 'nothing changed: Save is disabled');

  changeInput(control('repeat'), 'days');
  tree = await page.settle();
  assert.ok(control('every_days'));
  changeInput(control('every_days'), '1');
  tree = await page.settle();
  assert.equal(save().props.disabled, true, 'every_days outside 2-30 cannot be saved');
  changeInput(control('every_days'), '3');
  changeInput(control('prepare'), '  Send the first task  ');
  tree = await page.settle();
  fail = Object.assign(new Error('Bad'), {status: 400, detail: {code: 'invalid_argument', message: 'prepare needs a due time', field: 'prepare'}});
  await click(form(), 'Save changes to Start the Python plan');
  tree = await page.settle();
  let posts = calls.filter(c => c.options && c.options.method === 'POST');
  assert.equal(posts.length, 1);
  assert.equal(posts[0].path, '/commitments/commit-s/update');
  assert.deepEqual(posts[0].options.body, {repeat: 'days', every_days: 3, prepare: 'Send the first task'}, 'only the changed fields; due and output untouched');
  assert.match(text(alerts(manageCardByLabel(tree, 'Commitments'))[0]), /Could not update the commitment\..*prepare needs a due time/);
  assert.ok(form(), 'the form stays open with the values after an error');
  await click(alerts(manageCardByLabel(tree, 'Commitments'))[0], 'Retry');
  tree = await page.settle();
  posts = calls.filter(c => c.options && c.options.method === 'POST');
  assert.equal(posts.length, 2, 'Retry resends the same change');
  assert.deepEqual(posts[1].options.body, posts[0].options.body);
  assert.equal(details().props.open, false, 'a saved edit closes the form and reloads the list');
  assert.ok(calls.filter(c => c.path.startsWith('/commitments') && !c.options).length >= 2);

  // A due change alone is a snooze of this occurrence; clearing prepare disables output and never sends it.
  details().props.onToggle({target: {open: true}});
  tree = await page.settle();
  assert.match(text(form()), /moves only this occurrence/);
  changeInput(control('due'), '2030-01-02T08:15');
  changeInput(control('prepare'), '');
  tree = await page.settle();
  assert.equal(control('output').props.disabled, true);
  await click(form(), 'Save changes to Start the Python plan');
  tree = await page.settle();
  posts = calls.filter(c => c.options && c.options.method === 'POST');
  assert.deepEqual(posts[2].options.body, {due_at: Math.floor(new Date('2030-01-02T08:15').getTime() / 1000), prepare: ''});

  // Cancel closes without a POST; a plain row's form offers Repeat none and Output disabled until prepare is typed.
  const plainDetails = () => nodes(row('Pay the rent')).find(n => n.tag === 'details');
  plainDetails().props.onToggle({target: {open: true}});
  tree = await page.settle();
  const plainForm = () => nodes(row('Pay the rent')).find(n => n.props.role === 'group' && n.props['aria-label'] === 'Edit Pay the rent');
  const plainControl = f => nodes(plainForm()).find(n => n.props.id === 'muse-commit-commit-1-' + f);
  assert.equal(plainControl('repeat').props.value, 'none');
  assert.equal(plainControl('output').props.disabled, true);
  changeInput(plainControl('prepare'), 'Check the balance first');
  tree = await page.settle();
  assert.equal(plainControl('output').props.disabled, false);
  await click(plainForm(), 'Cancel editing Pay the rent');
  tree = await page.settle();
  assert.equal(plainDetails().props.open, false);
  assert.equal(calls.filter(c => c.options && c.options.method === 'POST').length, 3, 'Cancel sends nothing');
  page.unmount();
});

// -- v0.9 Manage redesign ---------------------------------------------------------------------
const tab = (tree, label) => nodes(tree).find(n => n.props.role === 'tab' && text(n).replace(/\s*\d+$/, '') === label);
const radio = (tree, group, label) => {
  const g = nodes(tree).find(n => n.props.role === 'radiogroup' && n.props['aria-label'] === group);
  assert.ok(g, 'radiogroup ' + group);
  return nodes(g).find(n => n.props.role === 'radio' && text(n) === label);
};
async function manageWith(request) {
  const page = mount(request, null);
  let tree = await page.settle();
  await click(tree, 'Manage');
  return {page, tree: await page.settle()};
}

test('museSummaryText, museRangeNote and musePaceOf read hours, limits, features and presets', () => {
  const writes = ['brief', 'meeting_prep', 'drafts'];
  assert.deepEqual(museSummaryText({start_hour: 7, end_hour: 22, daily_max: 3, brief: true, drafts: true}, writes),
    {hours: '07:00–22:00', perDay: 'up to 3 of its own a day', featuresOn: 2, featuresTotal: 3});
  assert.equal(museSummaryText({start_hour: 22, end_hour: 6}, []).hours, '22:00–06:00 overnight');
  assert.equal(museSummaryText({start_hour: 7, end_hour: 7}, []).hours, 'at any hour');
  for (const v of [null, 0]) assert.equal(museSummaryText({daily_max: v}, []).perDay, 'no limit on its own messages');
  assert.equal(museRangeNote(7, 22), '');
  assert.equal(museRangeNote(20, 4), 'Overnight: 20:00 tonight to 04:00 tomorrow.');
  assert.match(museRangeNote(9, 9), /any hour/);
  assert.equal(museRangeNote(23, 24), '');
  assert.equal(museSummaryText({start_hour: 9, end_hour: 24}, []).hours, '09:00–24:00');
  for (const name of ['quiet', 'normal', 'chatty']) assert.equal(musePaceOf(MUSE_PACE[name]), name);
  assert.equal(musePaceOf({...MUSE_PACE.normal, daily_max: 0}), 'custom', 'normal caps Muse at 3');
  assert.equal(musePaceOf({...MUSE_PACE.chatty, bundle_max: 5}), 'custom');
  assert.equal(musePaceOf({...MUSE_PACE.quiet, ordinary_per_day: undefined}), 'custom');
  assert.equal(musePaceOf({...MUSE_PACE.normal, ordinary_per_day: undefined}), 'normal', 'missing equals no limit');
  assert.deepEqual(museLimitChoices('daily_max', {type: ['integer', 'null'], minimum: 0}), ['none', 'upto'], '0 already means no limit');
  assert.deepEqual(museLimitChoices('urgent_per_day', {type: 'integer', minimum: 0}), ['upto', 'off'], 'urgent has no No limit');
  assert.deepEqual(museLimitChoices('ordinary_per_day', {type: ['integer', 'null'], minimum: 0}), ['none', 'upto', 'off']);
  assert.equal(museLimitMode('daily_max', '0'), 'none');
  assert.equal(museLimitMode('urgent_per_day', '0'), 'off');
  assert.equal(museLimitMode('ordinary_per_day', ''), 'none');
  assert.equal(museLimitMode('ordinary_per_day', '4'), 'upto');
});

test('museFenceSummary counts reads on, added entries, web jobs and only refused tools not added yet', () => {
  const cat = {builtins: [{name: 'a'}, {name: 'b'}, {name: 'hq1', switch: 'fence_hq'}]};
  const fd = {on: true, hq: false, allow: ['a', 'b', 'hq1'], commands: [], tools: [{name: 'x'}], web: ['feed']};
  assert.deepEqual(museFenceSummary(fd, cat, [{name: 'x'}, {name: 'y'}]), {text: '2 built-in reads · 1 tool added · web for 1 job', refused: 1});
  assert.equal(museFenceSummary({...fd, hq: true}, cat, []).text.split(' · ')[0], '3 built-in reads');
  assert.equal(museFenceSummary({...fd, allow: ['a'], tools: [], web: []}, cat).text, '1 built-in read · no web');
  assert.equal(museFenceSummary({...fd, allow: []}, cat).text.split(' · ')[0], '0 built-in reads');
  assert.equal(museFenceSummary({...fd, on: false}, cat, []).text, 'Read-only is OFF');
});

test('museDueToday and museSentToday split at local midnight and skip rows without a time', () => {
  const now = new Date(2026, 5, 10, 15, 0).getTime() / 1000;
  const at = (d, h) => new Date(2026, 5, d, h, 0).getTime() / 1000;
  const items = [{id: 'late', state: 'open', due_at: at(10, 23)}, {id: 'old', state: 'open', due_at: at(8, 9)},
    {id: 'tomorrow', state: 'open', due_at: at(11, 0)}, {id: 'none', state: 'open', due_at: null}, {id: 'done', state: 'done', due_at: at(10, 9)}];
  assert.deepEqual(museDueToday(items, now).map(c => c.id), ['old', 'late']);
  assert.deepEqual(museSentToday([{id: 'y', sent_at: at(9, 23)}, {id: 't', sent_at: at(10, 0)}, {id: 'n', sent_at: null}], now).map(n => n.id), ['t']);
});

test('Manage opens on Today; Settings is a keyboard tab and its controls stay in the tree while hidden', async () => {
  const {page, tree} = await manageWith(async path => path === '/settings' ? settingsFull() : api()(path));
  const list = nodes(tree).find(n => n.props.role === 'tablist' && n.props['aria-label'] === 'Manage views');
  assert.ok(list);
  assert.equal(tab(tree, 'Today').props['aria-selected'], true);
  assert.equal(tab(tree, 'Today').props.tabIndex, 0);
  assert.equal(tab(tree, 'Settings').props.tabIndex, -1);
  const settingsPanel = () => nodes(page.settle && tree).find(n => n.props.id === 'muse-panel-settings');
  assert.equal(settingsPanel().props.hidden, true);
  assert.ok(inputById(tree, 'muse-pref-start-time'), 'settings controls render while hidden');
  list.props.onKeyDown({key: 'ArrowRight', preventDefault() {}});
  const next = await page.settle();
  assert.equal(tab(next, 'Settings').props['aria-selected'], true);
  assert.equal(nodes(next).find(n => n.props.id === 'muse-panel-settings').props.hidden, false);
  assert.equal(nodes(next).find(n => n.props.id === 'muse-panel-today').props.hidden, true);
  for (const id of ['muse-g-when', 'muse-g-much', 'muse-g-tools']) assert.ok(nodes(next).some(n => n.props.id === id), id);
  page.unmount();
});

test('A pace preset stages its six fields, nothing is sent before Save, Save sends one PUT and Discard restores', async () => {
  const puts = [];
  const base = settingsFull();
  const {page, tree} = await manageWith(async (path, scope, opts) => {
    if (path === '/preferences') { puts.push(opts.body); return {preferences: savedPrefs(base.preferences, opts.body, 'r2')}; }
    return path === '/settings' ? base : api()(path);
  });
  assert.equal(radio(tree, 'Pace', 'Normal').props['aria-checked'], true, 'the shipped defaults are Normal');
  await radio(tree, 'Pace', 'Quiet').props.onClick();
  let t = await page.settle();
  assert.equal(puts.length, 0);
  assert.equal(radio(t, 'Pace', 'Quiet').props['aria-checked'], true);
  assert.equal(inputById(t, 'muse-pref-min_gap_minutes').props.value, '240');
  assert.ok(unsavedBadge(t));
  assert.ok(text(t).includes('6 unsaved changes'), 'all six pace fields differ from Normal');
  await click(t, 'Discard');
  t = await page.settle();
  assert.equal(radio(t, 'Pace', 'Normal').props['aria-checked'], true);
  await radio(t, 'Pace', 'Chatty').props.onClick();
  t = await page.settle();
  await click(t, 'Save');
  await page.settle();
  assert.deepEqual(puts, [{expected_revision: 'r1', daily_max: 6, min_gap_minutes: 60, bundle_max: 4, time_sensitive_per_day: 6, urgent_per_day: 3}]);
  page.unmount();
});

test('Limit choices map No limit to null and Off to 0, and the stepper clamps at the schema ends', async () => {
  const puts = [];
  const base = settingsFull({values: {bundle_max: 5, topic_pause_days: 8}});
  const {page, tree} = await manageWith(async (path, scope, opts) => {
    if (path === '/preferences') { puts.push(opts.body); return {preferences: savedPrefs(base.preferences, opts.body, 'r2')}; }
    return path === '/settings' ? base : api()(path);
  });
  assert.equal(radio(tree, "Muse's own messages a day", 'Off'), undefined, 'daily_max has no Off');
  assert.equal(radio(tree, 'Urgent notices a day', 'No limit'), undefined);
  await radio(tree, "Muse's own messages a day", 'No limit').props.onClick();
  let t = await page.settle();
  await radio(t, 'Time-sensitive notices a day', 'Off').props.onClick();
  t = await page.settle();
  assert.equal(buttons(t).find(b => b.props['aria-label'] === 'Increase Notices in one message').props.disabled, true);
  assert.equal(buttons(t).find(b => b.props['aria-label'] === 'Decrease Days a topic rests').props.disabled, true);
  await buttons(t).find(b => b.props['aria-label'] === 'Decrease Notices in one message').props.onClick();
  t = await page.settle();
  await click(t, 'Save');
  await page.settle();
  assert.deepEqual(puts, [{expected_revision: 'r1', daily_max: null, time_sensitive_per_day: 0, bundle_max: 4}]);
  page.unmount();
});

test('Every setting row has one control column; the stepper is off for No limit and Off and saving sends the same values', async () => {
  const puts = [];
  const base = settingsFull({values: {ordinary_per_day: null, urgent_per_day: 3}});
  const {page, tree} = await manageWith(async (path, scope, opts) => {
    if (path === '/preferences') { puts.push(opts.body); return {preferences: savedPrefs(base.preferences, opts.body, 'r2')}; }
    return path === '/settings' ? base : api()(path);
  });
  const rows = nodes(tree).filter(n => n.props.className === 'muse-set');
  assert.ok(rows.length >= 10);
  for (const row of rows) assert.equal(row.children.filter(c => c && c.props && /^muse-set-ctl\b/.test(c.props.className)).length, 1, 'one control column in ' + row.props['aria-labelledby']);
  for (const name of ['ordinary_per_day', 'time_sensitive_per_day', 'urgent_per_day', 'daily_max', 'topic_pause_after']) {
    const row = rows.find(r => r.props['aria-labelledby'] === 'muse-set-' + name);
    const ctl = row.children.find(c => c && c.props && c.props.className === 'muse-set-ctl');
    assert.ok(nodes(ctl).some(n => n.props.role === 'radiogroup') && nodes(ctl).some(n => n.props.className === 'muse-stepper'), name + ' radios and stepper in the control column');
  }
  const stepper = (t, name) => nodes(nodes(t).find(n => n.props.className === 'muse-set' && n.props['aria-labelledby'] === 'muse-set-' + name)).find(n => n.props.className === 'muse-stepper');
  const off = (t, name) => nodes(stepper(t, name)).filter(n => n.tag === 'button' || n.tag === 'input').map(n => n.props.disabled);
  assert.deepEqual(off(tree, 'ordinary_per_day'), [true, true, true], 'No limit disables the stepper');
  assert.equal(inputById(tree, 'muse-pref-ordinary_per_day').props.value, '', 'the value is kept');
  assert.deepEqual(off(tree, 'time_sensitive_per_day'), [false, false, false], 'Up to keeps it live');
  await radio(tree, 'Time-sensitive notices a day', 'Off').props.onClick();
  let t = await page.settle();
  assert.deepEqual(off(t, 'time_sensitive_per_day'), [true, true, true], 'Off disables the stepper');
  assert.equal(inputById(t, 'muse-pref-time_sensitive_per_day').props.value, '0');
  await radio(t, 'Everyday notices a day', 'Up to').props.onClick();
  t = await page.settle();
  assert.equal(off(t, 'ordinary_per_day').some(Boolean), false, 'Up to enables it again');
  await radio(t, 'Everyday notices a day', 'No limit').props.onClick();
  await radio(t, "Muse's own messages a day", 'No limit').props.onClick();
  t = await page.settle();
  await click(t, 'Save');
  await page.settle();
  assert.deepEqual(puts, [{expected_revision: 'r1', time_sensitive_per_day: 0, daily_max: null}]);
  page.unmount();
});

test('How much rows: stepper before the bar, idle on No limit and Off, unit for bundle_max, hint kept for screen readers', async () => {
  const base = settingsFull({values: {ordinary_per_day: null, time_sensitive_per_day: 0, urgent_per_day: 3}});
  const {page, tree} = await manageWith(async path => path === '/settings' ? base : api()(path));
  const row = name => nodes(tree).find(n => n.props.className === 'muse-set' && n.props['aria-labelledby'] === 'muse-set-' + name);
  const field = name => nodes(row(name)).find(n => n.tag === 'span' && /^muse-field\b/.test(n.props.className));
  assert.equal(field('ordinary_per_day').props.className, 'muse-field muse-idle', 'No limit hides the stepper');
  assert.equal(field('time_sensitive_per_day').props.className, 'muse-field muse-idle', 'Off hides the stepper');
  assert.equal(field('urgent_per_day').props.className, 'muse-field', 'Up to shows it');
  assert.equal(field('bundle_max').props.className, 'muse-field', 'a row without choices is never idle');
  for (const id of ['muse-pref-start-time', 'muse-pref-end-time']) assert.ok(!nodes(tree).some(n => /muse-idle/.test(n.props.className || '') && nodes(n).includes(inputById(tree, id))), id + ' is never idle');
  assert.equal(text(nodes(row('bundle_max')).find(n => n.props.className === 'muse-unit')), 'notices');
  for (const name of ['ordinary_per_day', 'urgent_per_day', 'daily_max', 'topic_pause_after']) {
    const all = nodes(row(name));
    const stepper = all.findIndex(n => n.props.className === 'muse-stepper'), bar = all.findIndex(n => n.props.role === 'radiogroup');
    assert.ok(stepper >= 0 && bar > stepper, name + ': the stepper comes before the bar, so tab order matches the layout');
  }
  const hint = nodes(field('urgent_per_day')).find(n => n.props.className === 'muse-field-hint');
  assert.ok(hint && text(hint), 'the hint stays in the DOM');
  assert.match(inputById(tree, 'muse-pref-urgent_per_day').props['aria-describedby'], new RegExp('\\b' + hint.props.id + '\\b'), 'and describes the input');
  page.unmount();
});

test('A nested fold toggling does not open or close the fold around it', async () => {
  const {page, tree} = await fenceManage(async () => ({}));
  const outer = t => nodes(t).find(n => n.tag === 'details' && n.props.className === 'muse-disclose muse-card');
  const el = open => ({open});
  let t = tree, own = el(true);
  outer(t).props.onToggle({target: own, currentTarget: own});
  t = await page.settle();
  assert.equal(outer(t).props.open, true, 'the outer fold opens');
  // React bubbles an inner <details> toggle to the outer onToggle; its target is the closed inner fold
  outer(t).props.onToggle({target: el(false), currentTarget: el(true)});
  t = await page.settle();
  assert.equal(outer(t).props.open, true, 'closing an inner fold leaves the outer one open');
  own = el(false);
  outer(t).props.onToggle({target: own, currentTarget: own});
  t = await page.settle();
  assert.equal(outer(t).props.open, false, 'the outer fold still closes');
  page.unmount();
});

test('Switch rows save only their field and show Saving… then Saved', async () => {
  const hold = deferred(), puts = [];
  const {page, tree} = await manageWith(async (path, scope, opts) => {
    if (path === '/preferences') { puts.push(opts.body); await hold.promise; return {preferences: featureData({drafts: true}, undefined, 'r2').preferences}; }
    return path === '/settings' ? featureData() : api()(path);
  });
  inputById(tree, 'muse-feature-drafts').props.onChange({target: {checked: true}});
  let t = await page.settle();
  const state = () => text(nodes(t).find(n => n.tag === 'label' && nodes(n).includes(inputById(t, 'muse-feature-drafts'))));
  assert.match(state(), /Saving…/);
  hold.resolve();
  await flush();
  t = await page.settle();
  assert.match(state(), /Saved · On/);
  assert.deepEqual(puts, [{expected_revision: 'r1', drafts: true}]);
  page.unmount();
});

test('Interactive assistant is one more feature switch, shown only when /settings lists the field', async () => {
  for (const listed of [true, false]) {
    const data = featureData({}, ['brief', ...FEATURES, ...(listed ? ['interactive'] : [])]);
    if (listed) { data.preferences.fields.interactive = {type: 'boolean'}; data.preferences.defaults.interactive = true; delete data.preferences.values.interactive; }
    const {page, tree} = await manageWith(async path => path === '/settings' ? data : api()(path));
    const box = inputById(tree, 'muse-feature-interactive');
    assert.equal(Boolean(box), listed);
    if (listed) {
      assert.equal(box.props.role, 'switch');
      assert.equal(box.props.checked, true, 'defaults to on');
      assert.match(text(nodes(tree).find(n => n.props.id === box.props['aria-describedby'])), /Prepares reminders and follow-ups in the background/);
      assert.match(text(nodes(tree).find(n => n.tag === 'label' && nodes(n).includes(box))), /Interactive assistant/);
    }
    assert.equal(nodes(tree).some(n => n.props.id === 'muse-pref-interactive'), false, 'never a number field');
    page.unmount();
  }
});

test('Show Muse messages as cards is a switch, only when /settings lists native_ui, and saves native_ui alone', async () => {
  for (const listed of [true, false]) {
    const data = featureData({}, ['brief', ...FEATURES, ...(listed ? ['native_ui'] : [])]);
    if (listed) { data.preferences.fields.native_ui = {type: 'boolean'}; data.preferences.defaults.native_ui = false; delete data.preferences.values.native_ui; }
    const puts = [];
    const {page, tree} = await manageWith(async (path, scope, opts) => {
      if (path === '/preferences') { puts.push(opts.body); return {preferences: featureData({}, undefined, 'r2').preferences}; }
      return path === '/settings' ? data : api()(path);
    });
    const box = inputById(tree, 'muse-feature-native_ui');
    assert.equal(Boolean(box), listed);
    if (listed) {
      assert.equal(box.props.role, 'switch');
      assert.equal(box.props.checked, false, 'defaults to off');
      assert.match(text(nodes(tree).find(n => n.tag === 'label' && nodes(n).includes(box))), /Show Muse messages as cards/);
      assert.match(text(nodes(tree).find(n => n.props.id === box.props['aria-describedby'])), /silent on the phone/);
      box.props.onChange({target: {checked: true}});
      await page.settle();
      assert.deepEqual(puts, [{expected_revision: 'r1', native_ui: true}]);
    }
    page.unmount();
  }
});

test('Advanced group: every former chat-only field renders when listed and saves only its own key', async () => {
  const switches = ['proactive', 'weather_context', 'shadow', 'editions', 'lookback', 'ingest', 'usage_probe'];
  const modes = ['recheck', 'edition_editor'], texts = ['deliver', 'fade_question'], ints = ['goal_dormant_days', 'goal_fade_days'];
  const all = [...switches, ...modes, ...texts, ...ints];
  const data = featureData({}, ['brief', ...FEATURES, ...all]);
  const P = data.preferences;
  for (const n of switches) { P.fields[n] = {type: 'boolean'}; P.defaults[n] = n === 'proactive'; }
  for (const n of modes) { P.fields[n] = {type: 'string', enum: ['off', 'shadow', 'on']}; P.defaults[n] = 'off'; }
  P.fields.deliver = {type: ['string', 'null'], maxLength: 200}; P.defaults.deliver = null;
  P.fields.fade_question = {type: ['string', 'null'], maxLength: 500}; P.defaults.fade_question = null;
  for (const n of ints) { P.fields[n] = {type: ['integer', 'null'], minimum: 1, maximum: 365}; P.defaults[n] = 3; }
  for (const n of [...switches, ...modes, ...texts, ...ints]) delete P.values[n];
  const puts = []; let saves = 1;
  const {page, tree: first} = await manageWith(async (path, scope, opts) => {
    if (path === '/preferences') { puts.push(opts.body); return {preferences: {...P, revision: 'r' + (++saves)}}; }
    return path === '/settings' ? data : api()(path);
  });
  let tree = first;
  for (const n of switches) assert.equal(inputById(tree, 'muse-feature-' + n).props.role, 'switch', n);
  assert.equal(inputById(tree, 'muse-feature-proactive').props.checked, true, 'proactive defaults on');
  assert.equal(inputById(tree, 'muse-feature-shadow').props.checked, false);
  for (const n of ints) assert.ok(inputById(tree, 'muse-pref-' + n), n + ' is a number box');
  for (const n of texts) assert.ok(inputById(tree, 'muse-pref-' + n), n + ' is a text box');
  const group = label => nodes(tree).find(n => n.props.role === 'radiogroup' && n.props['aria-label'] === label);
  assert.ok(group('Check notices again before sending') && group('Edit each window before it goes'));
  assert.match(text(nodes(tree).find(n => n.props.id === inputById(tree, 'muse-feature-ingest').props['aria-describedby'])), /reloaded/);
  // a switch saves alone
  inputById(tree, 'muse-feature-shadow').props.onChange({target: {checked: true}});
  tree = await page.settle();
  assert.deepEqual(puts.pop(), {expected_revision: 'r1', shadow: true});
  // a mode saves alone
  buttonIn(group('Check notices again before sending'), 'On').props.onClick();
  tree = await page.settle();
  assert.deepEqual(puts.pop(), {expected_revision: 'r2', recheck: 'on'});
  // text fields wait for the Advanced Save button, blank means null
  changeInput(inputById(tree, 'muse-pref-deliver'), ' telegram ');
  changeInput(inputById(tree, 'muse-pref-fade_question'), 'Still on {title}?');
  tree = await page.settle();
  const adv = nodes(tree).find(n => n.tag === 'details' && /Advanced/.test(text(n)));
  assert.equal(puts.length, 0);
  buttonIn(adv, 'Save').props.onClick();
  tree = await page.settle();
  assert.deepEqual(puts.pop(), {expected_revision: 'r3', deliver: 'telegram', fade_question: 'Still on {title}?'});
  // goal days sit in Advanced and save with its button: an Off | After bar (the How much limit pattern) and a stepper in days
  const dormant = () => nodes(tree).find(n => n.tag === 'details' && /Advanced/.test(text(n)));
  const days = 'Days before Muse asks about a quiet goal', close = 'Days to answer before a goal is closed';
  assert.match(text(dormant()), /Off: Muse never asks/);
  assert.match(text(dormant()), /Off: never close it/);
  assert.equal(group(days).props.className, 'muse-seg muse-limit', 'the How much limit bar');
  assert.equal(buttonIn(group(days), 'After').props['aria-checked'], true, 'default 3 shows as After');
  assert.equal(inputById(tree, 'muse-pref-goal_dormant_days').props.value, '3');
  assert.equal(inputById(tree, 'muse-pref-goal_dormant_days').props.type, 'number');
  assert.ok(text(dormant()).includes('days'), 'the unit sits in the box');
  buttonIn(group(days), 'Off').props.onClick();
  tree = await page.settle();
  assert.equal(inputById(tree, 'muse-pref-goal_dormant_days').props.disabled, true, 'Off hides and disables the stepper');
  // After + 4 presses of + from the default 3 is 7
  for (let i = 0; i < 4; i++) { nodes(tree).find(n => n.tag === 'button' && n.props['aria-label'] === 'Increase ' + close).props.onClick(); tree = await page.settle(); }
  assert.equal(inputById(tree, 'muse-pref-goal_fade_days').props.value, '7');
  buttonIn(dormant(), 'Save').props.onClick();
  tree = await page.settle();
  const goalPut = puts.pop();  // the mock never stores values, so the earlier text drafts ride along
  assert.equal(goalPut.goal_dormant_days, null, 'Off saves null');
  assert.equal(goalPut.goal_fade_days, 7, 'After 7 saves 7');
  assert.equal(goalPut.expected_revision, 'r4');
  // After from Off restores the default, then saves it as a number
  buttonIn(group(days), 'After').props.onClick();
  tree = await page.settle();
  assert.equal(inputById(tree, 'muse-pref-goal_dormant_days').props.value, '3');
  // a box cleared mid-edit stays After (only the Off segment is Off); saving is refused until it has a number again
  changeInput(inputById(tree, 'muse-pref-goal_dormant_days'), '');
  tree = await page.settle();
  assert.equal(buttonIn(group(days), 'After').props['aria-checked'], true, 'a cleared box is not Off');
  assert.equal(inputById(tree, 'muse-pref-goal_dormant_days').props.disabled, false, 'the cleared box stays editable');
  assert.equal(buttonIn(dormant(), 'Save').props.disabled, true, 'an empty After is refused');
  changeInput(inputById(tree, 'muse-pref-goal_dormant_days'), '3');
  tree = await page.settle();
  changeInput(inputById(tree, 'muse-pref-goal_fade_days'), '0');
  tree = await page.settle();
  assert.equal(buttonIn(dormant(), 'Save').props.disabled, true, 'out of range is refused');
  // the text boxes show a placeholder so an empty box does not look broken
  assert.equal(inputById(tree, 'muse-pref-deliver').props.placeholder, 'Current route, e.g. bot-chat');
  assert.equal(inputById(tree, 'muse-pref-fade_question').props.placeholder, "Muse's own wording");
  page.unmount();
});

test('Advanced group is absent when /settings lists none of its fields', async () => {
  const {page, tree} = await manageWith(async path => path === '/settings' ? featureData() : api()(path));
  assert.equal(nodes(tree).some(n => n.tag === 'details' && /^Advanced/.test(text(n))), false);
  assert.equal(inputById(tree, 'muse-feature-shadow'), undefined);
  page.unmount();
});

test('Fence folds are catalog-driven, with an HQ family switch only when /settings returns fence_hq', async () => {
  const hq = [{name: 'device_location', kind: 'tool', command: 'device_location', off_by_default: true, switch: 'fence_hq'},
    {name: 'device_alarms', kind: 'tool', command: 'device_alarms', off_by_default: true, switch: 'fence_hq'}];
  const catalog = {...fenceCatalog, builtins: [...fenceCatalog.builtins, ...hq]};
  // without the preference: the family still lists, no extra switch
  let {page, tree} = await fenceManage(async () => { throw new Error('no save'); }, {fence_allow: ['himalaya.account.list']}, catalog);
  const folds = nodes(tree).filter(n => n.tag === 'details' && n.props.className === 'muse-disclose');
  const fold = title => folds.find(f => nodes(f).some(n => n.props.className === 'muse-h3' && text(n) === title));
  assert.match(text(fold('Built-in read commands').children[0]), /1 of 2 on/);
  assert.match(text(fold('Built-in read tools (phone)').children[0]), /0 of 1 on/);
  assert.ok(fold('Hermes HQ app device reads'));
  assert.equal(inputById(tree, 'muse-fence-hq'), undefined);
  assert.equal(nodes(tree).some(n => n.props.id === 'muse-pref-fence_hq'), false);
  page.unmount();
  // with it: a switch at the top of the HQ fold that saves with the permissions
  const puts = [];
  const schemas = {...fenceSchemas, fence_hq: {type: 'boolean'}};
  const base = settingsFull({values: {...fenceValues, fence_hq: false}, fields: schemas, writes: Object.keys(schemas)});
  page = mount(async (path, scope, opts) => {
    if (path === '/preferences') { puts.push(opts.body); return {preferences: savedPrefs(base.preferences, opts.body, 'r2')}; }
    return path === '/settings' ? {...base, fence: catalog} : api()(path);
  }, null);
  tree = await page.settle();
  await click(tree, 'Manage');
  tree = await page.settle();
  const box = inputById(tree, 'muse-fence-hq');
  assert.ok(box);
  assert.equal(box.props.role, 'switch');
  assert.equal(box.props.checked, false, 'off by default');
  const hqFold = nodes(tree).filter(n => n.tag === 'details' && nodes(n).includes(box)).at(-1);
  assert.match(text(hqFold.children[0]), /Hermes HQ app device reads.*Off/);
  assert.equal(nodes(hqFold.children[1]).find(n => n.tag === 'input'), box, 'the switch sits at the top of the fold');
  box.props.onChange();
  tree = await page.settle();
  assert.equal(puts.length, 0, 'it saves with Save permissions');
  await click(tree, 'Save permissions');
  await page.settle();
  assert.deepEqual(puts, [{expected_revision: 'r1', fence_hq: true}]);
  page.unmount();
});

test('fence_hq stays out of the generic settings list, booleans never get a number control, and Save still works', async () => {
  for (const hqOn of [true, false]) {
    const puts = [];
    const schemas = {...fenceSchemas, fence_hq: {type: 'boolean'}, interactive: {type: 'boolean'}, some_new_switch: {type: 'boolean'}};
    const base = settingsFull({values: {...fenceValues, fence_hq: hqOn, interactive: true, some_new_switch: false}, fields: schemas, writes: Object.keys(schemas)});
    const page = mount(async (path, scope, opts) => {
      if (path === '/preferences') { puts.push(opts.body); return {preferences: savedPrefs(base.preferences, opts.body, 'r2')}; }
      return path === '/settings' ? {...base, fence: fenceCatalog} : api()(path);
    }, null);
    let tree = await page.settle();
    await click(tree, 'Manage');
    tree = await page.settle();
    for (const name of Object.keys(schemas).filter(n => schemas[n].type === 'boolean'))
      assert.equal(nodes(tree).some(n => n.props.id === 'muse-pref-' + name), false, name + ' has no number control');
    assert.ok(!text(tree).includes('Fence hq'), 'no generic Fence hq field');
    assert.ok(!text(tree).includes('must be a whole number'), 'no stale error');
    assert.equal(inputById(tree, 'muse-feature-interactive').props.checked, true, 'interactive stays a switch');
    changeInput(inputById(tree, 'muse-pref-start-time'), '08:00');
    tree = await page.settle();
    await click(tree, 'Save');
    await page.settle();
    assert.deepEqual(puts, [{expected_revision: 'r1', start_hour: 8}]);
    page.unmount();
  }
});

test('The permissions fold is closed by default with its summary, and open when the fence is off', async () => {
  for (const on of [true, false]) {
    const {page, tree} = await fenceManage(async () => { throw new Error('no save'); }, {fence: on});
    const fold = nodes(tree).find(n => n.tag === 'details' && nodes(n).some(m => m.props['aria-label'] === 'Background job permissions'));
    assert.equal(Boolean(fold.props.open), !on);
    assert.match(text(fold.children[0]), on ? /3 built-in reads · web for 4 jobs/ : /Read-only is OFF/);
    page.unmount();
  }
});

test('Summary: one line on reach and features, Check in now posts /checkin, and medium health shows its fix once', async () => {
  const calls = [];
  const health = {available: true, level: 'medium', generated_at: '2026-06-10T10:00:00Z',
    invariants: [{id: 'fence_off', level: 'medium', detail: 'Read-only is off.', fix: 'Turn it back on in Settings.'}]};
  const {page, tree} = await manageWith(async (path, scope, opts) => {
    calls.push({path, opts});
    if (path === '/health') return health;
    if (path === '/settings') return {...settingsFull({writes: [...Object.keys(deliverySchemas), 'checkin']})};
    if (path === '/checkin') return {status: {state: 'requested'}};
    return api()(path);
  });
  const summary = manageCardByLabel(tree, 'Muse at a glance');
  assert.match(text(summary), /Muse reaches you 09:00–22:00, up to 3 of its own a day · 0 of 1 features on\./);
  assert.match(text(summary), /Fix: Turn it back on in Settings\./);
  assert.equal(manageCardByLabel(tree, 'Muse health'), undefined, 'no second health panel on Manage');
  await click(manageCardByLabel(tree, 'Brief me now'), 'Brief me now');
  await page.settle();
  assert.ok(calls.some(c => c.path === '/checkin' && c.opts && c.opts.method === 'POST'));
  page.unmount();
  const second = await manageWith(async path => path === '/health' ? {available: false} : path === '/settings' ? settingsFull() : api()(path));
  assert.match(text(manageCardByLabel(second.tree, 'Muse at a glance')), /No health check has run yet/);
  second.page.unmount();
});

test('Today: a due commitment is in Needs you with Done wired to the close route; empty Needs you explains itself', async () => {
  const now = Date.now() / 1000;
  const posts = [];
  let items = [{id: 'c1', what: 'Pay the rent', kind: 'reminder', state: 'open', due_at: now - 60, created: now - 9000}];
  const {page, tree} = await manageWith(async (path, scope, opts) => {
    if (opts) { posts.push({path, body: opts.body}); items = []; return {result: 'closed'}; }
    if (path === '/settings') return settingsWrites(['preferences']);
    if (path.startsWith('/commitments')) return {items, total: items.length, next_cursor: null, complete: true};
    if (path.startsWith('/notices')) return {items: [{id: 'n-old', state: 'sent', kind: 'tell', title: 'Old', sent_at: now - 3 * 86400}], total: 1, next_cursor: null, complete: true};
    return api()(path);
  });
  const needs = manageCardByLabel(tree, 'Needs you');
  assert.match(text(needs), /Pay the rent.*Overdue/);
  await click(needs, 'Done: Pay the rent');
  const t = await page.settle();
  assert.deepEqual(posts, [{path: '/commitments/c1/close', body: {state: 'done'}}]);
  assert.match(text(manageCardByLabel(t, 'Needs you')), /Nothing needs you right now/);
  assert.match(text(manageCardByLabel(t, 'Coming up')), /Nothing sent today/, 'yesterday is not today');
  page.unmount();
});

test('R14: Goals shows six sub-tabs (Calendar, then Follow-ups, first) with counts, Dates offers Remove, and Manage links to Commitments', async () => {
  const request = async path => {
    if (path === '/settings') return settingsWrites(['preferences']);
    if (path.startsWith('/commitments')) return {items: [{id: 'c1', what: 'Pay the rent', state: 'open', due_at: null}], total: 1, next_cursor: null, complete: true};
    if (path.startsWith('/loops')) return {items: [], total: 0, next_cursor: null, complete: true};
    if (path.startsWith('/annual-dates')) return {items: [{id: 'd1', label: 'Sam birthday', kind: 'birthday', month: 4, day: 2, state: 'active'}], total: 1, next_cursor: null, complete: true};
    return api()(path);
  };
  const page = mount(request, null);
  let tree = await page.settle();
  await click(tree, 'Manage');
  tree = await page.settle();
  assert.equal(manageCardByLabel(tree, 'Commitments'), undefined, 'Manage no longer has the commitments card');
  await click(tree, 'Planner tab');
  tree = await page.settle();
  const list = nodes(tree).find(n => n.props.role === 'tablist' && n.props['aria-label'] === 'Goals and reminders');
  assert.deepEqual(nodes(list).filter(n => n.props.role === 'tab').map(text), ['Calendar', 'Follow-ups 0', 'Goals 0', 'Commitments 1', 'Open loops 0', 'Dates 1']);
  assert.equal(tab(tree, 'Commitments').props['aria-selected'], true, 'the link opens Commitments');
  assert.ok(rowWith(tree, 'Commitments', 'Pay the rent'));
  tree = await goTo(page, 'Dates');
  assert.ok(rowWith(tree, 'Annual dates', 'Sam birthday'));
  assert.ok(buttonIn(rowWith(tree, 'Annual dates', 'Sam birthday'), 'Remove date: Sam birthday'), 'Remove replaces Stop in chat');
  page.unmount();
});

test('Accessibility smoke: inputs and selects are labelled, radios sit in labelled groups, and ids are unique', async () => {
  const schemas = {...fenceSchemas, fence_hq: {type: 'boolean'}};
  const base = settingsFull({values: {...fenceValues}, fields: schemas, writes: [...Object.keys(schemas), 'checkin', 'learning', 'ops']});
  const {page, tree} = await manageWith(async path => path === '/settings' ? {...base, fence: fenceCatalog} : api()(path));
  const all = nodes(tree);
  const labelled = n => n.props['aria-label'] || n.props['aria-labelledby'] || all.some(l => l.tag === 'label' && (l.props.htmlFor === n.props.id || nodes(l).includes(n)));
  for (const n of all.filter(n => n.tag === 'input' || n.tag === 'select' || n.tag === 'textarea')) assert.ok(labelled(n), 'unlabelled ' + n.tag + ' ' + n.props.id);
  for (const g of all.filter(n => nodes(n).some(m => m !== n && m.props.role === 'radio') && n.props.role === 'radiogroup')) assert.ok(g.props['aria-label']);
  for (const r of all.filter(n => n.props.role === 'radio')) assert.ok(all.some(g => g.props.role === 'radiogroup' && g.props['aria-label'] && nodes(g).includes(r)));
  const ids = all.map(n => n.props.id).filter(Boolean);
  assert.deepEqual(ids.filter((id, i) => ids.indexOf(id) !== i), [], 'duplicate ids');
  page.unmount();
});

test('Nothing removed: every writable preference field renders exactly one primary control', async () => {
  const {page, tree} = await manageWith(async path => path === '/settings' ? settingsFull() : api()(path));
  const ids = {brief: 'muse-brief', timed_reminders_quiet_hours: 'muse-timed-reminders', blocked_topics: 'muse-pref-blocked_topics-input',
    start_hour: 'muse-pref-start-time', end_hour: 'muse-pref-end-time'};
  for (const name of Object.keys(deliverySchemas)) {
    const id = ids[name] || 'muse-pref-' + name;
    assert.equal(nodes(tree).filter(n => n.props.id === id).length, 1, name);
  }
  page.unmount();
});

test('Unsaved limit drafts survive a trip to another tab and back while the revision is unchanged', async () => {
  const {page, tree} = await manageWith(async path => path === '/settings' ? settingsFull() : api()(path));
  changeInput(inputById(tree, 'muse-pref-end-time'), '20:00');
  let t = await page.settle();
  await click(t, 'Feed');
  t = await page.settle();
  await click(t, 'Manage');
  t = await page.settle();
  assert.equal(inputById(t, 'muse-pref-end-time').props.value, '20:00');
  assert.ok(unsavedBadge(t));
  page.unmount();
});

test('Staged permissions, including the HQ switch, survive an immediate switch save that bumps the revision', async () => {
  const schemas = {...fenceSchemas, fence_hq: {type: 'boolean'}};
  const hq = [{name: 'device_location', kind: 'tool', command: 'device_location', switch: 'fence_hq'}];
  let base = settingsFull({values: {...fenceValues, fence_hq: false}, fields: schemas, writes: Object.keys(schemas)});
  const puts = [];
  const page = mount(async (path, scope, opts) => {
    if (path === '/preferences') { puts.push(opts.body); base = {...base, preferences: savedPrefs(base.preferences, opts.body, 'r' + (puts.length + 1))}; return {preferences: base.preferences}; }
    return path === '/settings' ? {...base, fence: {...fenceCatalog, builtins: [...fenceCatalog.builtins, ...hq]}} : api()(path);
  }, null);
  let tree = await page.settle();
  await click(tree, 'Manage');
  tree = await page.settle();
  inputById(tree, 'muse-fence-hq').props.onChange();
  tree = await page.settle();
  inputById(tree, 'muse-brief').props.onChange({target: {checked: true}});
  tree = await page.settle();
  assert.equal(inputById(tree, 'muse-fence-hq').props.checked, true, 'the HQ draft is still staged');
  await click(tree, 'Save permissions');
  tree = await page.settle();
  assert.deepEqual(puts, [{expected_revision: 'r1', brief: true}, {expected_revision: 'r2', fence_hq: true}]);
  assert.equal(nodes(tree).some(n => n.props.role === 'status' && text(n) === 'Unsaved permission changes'), false, 'a saved draft is the new baseline');
  page.unmount();
});

test('Switching HQ on with an explicit allow list also ticks the HQ tools; switching it off leaves them', async () => {
  const schemas = {...fenceSchemas, fence_hq: {type: 'boolean'}};
  const hq = ['device_location', 'device_alarms'].map(name => ({name, kind: 'tool', command: name, switch: 'fence_hq'}));
  const catalog = {...fenceCatalog, builtins: [...fenceCatalog.builtins, ...hq]};
  const puts = [];
  const base = settingsFull({values: {...fenceValues, fence_hq: false, fence_allow: ['reminders.status']}, fields: schemas, writes: Object.keys(schemas)});
  const page = mount(async (path, scope, opts) => {
    if (path === '/preferences') { puts.push(opts.body); return {preferences: savedPrefs(base.preferences, opts.body, 'r2')}; }
    return path === '/settings' ? {...base, fence: catalog} : api()(path);
  }, null);
  let tree = await page.settle();
  await click(tree, 'Manage');
  tree = await page.settle();
  inputById(tree, 'muse-fence-hq').props.onChange();
  tree = await page.settle();
  for (const name of ['device_location', 'device_alarms']) assert.equal(checkbox(tree, 'Allow ' + name).props.checked, true, name);
  assert.equal(checkbox(tree, 'Allow himalaya account list').props.checked, false, 'other built-ins unchanged');
  inputById(tree, 'muse-fence-hq').props.onChange();
  tree = await page.settle();
  assert.equal(checkbox(tree, 'Allow device_location').props.checked, true, 'switching off keeps them');
  inputById(tree, 'muse-fence-hq').props.onChange();
  tree = await page.settle();
  await click(tree, 'Save permissions');
  await page.settle();
  assert.deepEqual(puts, [{expected_revision: 'r1', fence_hq: true, fence_allow: ['reminders.status', 'device_location', 'device_alarms']}]);
  page.unmount();
});

test('MUSE_PACE matches the kernel PACE table so the presets cannot drift', () => {
  const py = read('../hermes_muse/kernel/common.py');
  const table = /^PACE = (\{[\s\S]*?\}\})$/m.exec(py);
  assert.ok(table, 'PACE table found in common.py');
  const parsed = JSON.parse(table[1].replace(/\bNone\b/g, 'null'));
  assert.deepEqual(Object.fromEntries(Object.entries(parsed).map(([k, v]) => [k.toLowerCase(), v])), MUSE_PACE);
});

test('A permissions draft is dropped with a notice when chat narrowed a fence field, and Save permissions sends nothing stale', async () => {
  const schemas = {...fenceSchemas, fence_hq: {type: 'boolean'}};
  const hq = [{name: 'device_location', kind: 'tool', command: 'device_location', switch: 'fence_hq'}];
  const tool = {name: 'mcp_notes_search', jobs: ['patrol']};
  let base = settingsFull({values: {...fenceValues, fence_hq: false, fence_tools: [tool]}, fields: schemas, writes: Object.keys(schemas)});
  const puts = [];
  const page = mount(async (path, scope, opts) => {
    if (path === '/preferences') { puts.push(opts.body); return {preferences: savedPrefs(base.preferences, opts.body, 'r9')}; }
    return path === '/settings' ? {...base, fence: {...fenceCatalog, builtins: [...fenceCatalog.builtins, ...hq]}} : api()(path);
  }, null);
  let tree = await page.settle();
  await click(tree, 'Manage');
  tree = await page.settle();
  inputById(tree, 'muse-fence-hq').props.onChange();
  tree = await page.settle();
  assert.equal(inputById(tree, 'muse-fence-hq').props.checked, true);
  // chat removes the tool (a narrowing) while the draft is staged; the page reloads settings
  base = settingsFull({values: {...fenceValues, fence_hq: false, fence_tools: []}, revision: 'r2', fields: schemas, writes: Object.keys(schemas)});
  await click(tree, 'Feed');
  tree = await page.settle();
  await click(tree, 'Manage');
  tree = await page.settle();
  assert.equal(inputById(tree, 'muse-fence-hq').props.checked, false, 'the stale draft is dropped');
  const card = manageCardByLabel(tree, 'Background job permissions');
  assert.ok(alerts(card).some(n => /Changed elsewhere/.test(text(n))), 'the fold says why');
  assert.ok(!text(card).includes('mcp_notes_search'), 'the narrowed tool is not shown again');
  assert.equal(buttons(tree).find(b => text(b) === 'Save permissions').props.disabled, true, 'nothing stale to save');
  assert.deepEqual(puts, []);
  page.unmount();
});

// Settings round 3: quarter-hour waking hours, quiet switch state lines, Next brief in its row, the fence switch and Add buttons.
const QUARTER = {type: 'integer', minimum: 0, maximum: 45, enum: [0, 15, 30, 45], description: 'minute the waking window starts/ends (with start_hour/end_hour); end_hour 24 needs 0'};
const minuteSchemas = {...deliverySchemas, start_minute: QUARTER, end_minute: QUARTER}; // exact shape of surface.preferences_fields()
const minuteSettings = (values = {}, revision = 'r1') => settingsFull({values: {start_minute: 0, end_minute: 0, ...values}, revision, fields: minuteSchemas, writes: Object.keys(minuteSchemas)});
const minuteManage = async (values, puts = []) => manageWith(async (path, scope, opts) => {
  if (path === '/preferences') { puts.push(opts.body); return {preferences: savedPrefs(minuteSettings(values).preferences, opts.body, 'r2')}; }
  return path === '/settings' ? minuteSettings(values) : api()(path);
});
const saveButton = tree => buttons(tree).find(b => text(b) === 'Save');

test('Waking hours step 15 minutes and wrap: start 23:45 → 00:00, end 24:00 → 00:15 → 24:00; minutes are not How much rows', async () => {
  const puts = [];
  const {page, tree} = await minuteManage({start_hour: 23, start_minute: 45, end_hour: 24}, puts);
  assert.equal(inputById(tree, 'muse-pref-start-time').props.value, '23:45');
  assert.equal(inputById(tree, 'muse-pref-end-time').props.value, '00:00', 'end 24:00 shows as 00:00 (a time input has no 24:00)');
  for (const n of ['start_minute', 'end_minute']) assert.equal(nodes(tree).filter(x => x.props.id === 'muse-pref-' + n || x.props.id === 'muse-set-' + n).length, 0, n + ' has no row of its own');
  await click(tree, 'Start time 15 minutes later');
  let t = await page.settle();
  assert.equal(inputById(t, 'muse-pref-start-time').props.value, '00:00');
  await click(t, 'End time 15 minutes later');
  t = await page.settle();
  assert.equal(inputById(t, 'muse-pref-end-time').props.value, '00:15');
  await click(t, 'End time 15 minutes earlier');
  t = await page.settle();
  assert.equal(inputById(t, 'muse-pref-end-time').props.value, '00:00');
  await click(t, 'Start time 15 minutes earlier');
  t = await page.settle();
  assert.equal(inputById(t, 'muse-pref-start-time').props.value, '23:45', 'back where it started');
  await click(t, 'Start time 15 minutes earlier');
  t = await page.settle();
  await click(t, 'Save');
  await page.settle();
  assert.deepEqual(puts, [{expected_revision: 'r1', start_minute: 30}], 'only the changed part of the time is sent');
  page.unmount();
});

test('Typed 7:30 saves start_hour and start_minute; 7:20 shows the field error and turns Save off', async () => {
  const puts = [];
  const {page, tree} = await minuteManage({}, puts);
  changeInput(inputById(tree, 'muse-pref-start-time'), '7:20');
  let t = await page.settle();
  inputById(t, 'muse-pref-start-time').props.onBlur(); // the error shows once the box is left
  t = await page.settle();
  const bad = inputById(t, 'muse-pref-start-time');
  assert.equal(bad.props['aria-invalid'], true);
  assert.match(bad.props['aria-describedby'], /muse-pref-start-time-error/);
  assert.equal(text(nodes(t).find(n => n.props.id === 'muse-pref-start-time-error')), 'Use HH:MM in 15-minute steps, for example 07:30.');
  assert.equal(saveButton(t).props.disabled, true, 'Save is off while the time is invalid');
  assert.equal(inputById(t, 'muse-pref-start-time').props.value, '7:20', 'blur keeps an invalid entry for fixing');
  changeInput(inputById(t, 'muse-pref-start-time'), '7:30');
  t = await page.settle();
  assert.equal(inputById(t, 'muse-pref-start-time').props['aria-invalid'], undefined);
  inputById(t, 'muse-pref-start-time').props.onBlur();
  t = await page.settle();
  assert.equal(inputById(t, 'muse-pref-start-time').props.value, '07:30', 'normalised on blur');
  assert.equal(text(nodes(t).find(n => n.props.role === 'note') || {children: []}), '', 'not overnight');
  assert.equal(saveButton(t).props.disabled, false);
  await click(t, 'Save');
  await page.settle();
  assert.deepEqual(puts, [{expected_revision: 'r1', start_hour: 7, start_minute: 30}]);
  page.unmount();
});

test('Without minute fields in /settings the boxes show HH:00, step one hour and send only the hour', async () => {
  const puts = [];
  const {page, tree} = await manageWith(async (path, scope, opts) => {
    if (path === '/preferences') { puts.push(opts.body); return {preferences: savedPrefs(settingsFull().preferences, opts.body, 'r2')}; }
    return path === '/settings' ? settingsFull({values: {start_minute: 30}}) : api()(path);
  });
  assert.equal(inputById(tree, 'muse-pref-start-time').props.value, '09:00', 'an unlisted minute is not shown');
  assert.equal(buttonIn(tree, 'Start time 15 minutes later'), undefined);
  changeInput(inputById(tree, 'muse-pref-start-time'), '7:30');
  let t = await page.settle();
  inputById(t, 'muse-pref-start-time').props.onBlur(); // the error shows once the box is left
  t = await page.settle();
  assert.equal(text(nodes(t).find(n => n.props.id === 'muse-pref-start-time-error')), 'Use HH:MM in whole hours, for example 07:00.');
  assert.equal(saveButton(t).props.disabled, true);
  await click(t, 'Start time 1 hour later');
  t = await page.settle();
  assert.equal(inputById(t, 'muse-pref-start-time').props.value, '10:00', 'a step replaces the bad entry');
  await click(t, 'Save');
  await page.settle();
  assert.deepEqual(puts, [{expected_revision: 'r1', start_hour: 10}], 'no minute field is sent');
  page.unmount();
});

test('Time inputs: type=time with step 900, HH:MM values, end 00:00 means 24:00 and an unchanged end 24 sends nothing', async () => {
  const puts = [];
  const {page, tree} = await minuteManage({start_hour: 7, start_minute: 30, end_hour: 24}, puts);
  for (const id of ['muse-pref-start-time', 'muse-pref-end-time']) {
    assert.equal(inputById(tree, id).props.type, 'time', id);
    assert.equal(inputById(tree, id).props.step, 900, id + ' steps 15 minutes');
  }
  assert.equal(inputById(tree, 'muse-pref-start-time').props.value, '07:30');
  assert.equal(inputById(tree, 'muse-pref-end-time').props.value, '00:00');
  assert.match(text(nodes(tree).find(n => n.props.id === 'muse-pref-end-time-hint')), /00:00 is midnight/);
  changeInput(inputById(tree, 'muse-pref-end-time'), '00:00');
  let t = await page.settle();
  assert.equal(saveButton(t).props.disabled, true, 'picking the same midnight is no change');
  changeInput(inputById(t, 'muse-pref-start-time'), '08:15');
  t = await page.settle();
  await click(t, 'Save');
  await page.settle();
  assert.deepEqual(puts, [{expected_revision: 'r1', start_hour: 8, start_minute: 15}], 'end_hour 24 is not sent');
  page.unmount();
});

test('Setting the end to 00:00 saves end_hour 24 and end_minute 0; an off-grid 07:20 is an error, not snapped', async () => {
  const puts = [];
  const {page, tree} = await minuteManage({end_hour: 22, end_minute: 15}, puts);
  changeInput(inputById(tree, 'muse-pref-start-time'), '07:20');
  let t = await page.settle();
  inputById(t, 'muse-pref-start-time').props.onBlur();
  t = await page.settle();
  assert.equal(inputById(t, 'muse-pref-start-time').props.value, '07:20', 'kept as picked');
  assert.equal(inputById(t, 'muse-pref-start-time').props['aria-invalid'], true);
  assert.equal(text(nodes(t).find(n => n.props.id === 'muse-pref-start-time-error')), 'Use HH:MM in 15-minute steps, for example 07:30.');
  assert.equal(saveButton(t).props.disabled, true);
  changeInput(inputById(t, 'muse-pref-start-time'), '09:00');
  t = await page.settle();
  changeInput(inputById(t, 'muse-pref-end-time'), '00:00');
  t = await page.settle();
  assert.equal(saveButton(t).props.disabled, false);
  await click(t, 'Save');
  await page.settle();
  assert.deepEqual(puts, [{expected_revision: 'r1', end_hour: 24, end_minute: 0}]);
  page.unmount();
});

test('Without minute fields the time inputs step 3600 and − and + wrap by the hour', async () => {
  const {page, tree} = await manageWith(async path => path === '/settings' ? settingsFull({values: {start_hour: 23, end_hour: 24}}) : api()(path));
  assert.equal(inputById(tree, 'muse-pref-start-time').props.step, 3600);
  assert.equal(inputById(tree, 'muse-pref-end-time').props.step, 3600);
  await click(tree, 'Start time 1 hour later');
  let t = await page.settle();
  assert.equal(inputById(t, 'muse-pref-start-time').props.value, '00:00');
  await click(t, 'End time 1 hour later');
  t = await page.settle();
  assert.equal(inputById(t, 'muse-pref-end-time').props.value, '01:00');
  await click(t, 'End time 1 hour earlier');
  t = await page.settle();
  assert.equal(inputById(t, 'muse-pref-end-time').props.value, '00:00', 'back to midnight (24:00)');
  page.unmount();
});

test('Mid-edit the time error waits for blur while Save is already off; editing again hides it until the next blur', async () => {
  const {page, tree} = await minuteManage({});
  changeInput(inputById(tree, 'muse-pref-start-time'), ''); // a time input reports '' while a segment is incomplete
  let t = await page.settle();
  assert.equal(inputById(t, 'muse-pref-start-time').props['aria-invalid'], undefined, 'no error mid-edit');
  assert.equal(nodes(t).find(n => n.props.id === 'muse-pref-start-time-error'), undefined);
  assert.equal(saveButton(t).props.disabled, true, 'Save is off while incomplete');
  inputById(t, 'muse-pref-start-time').props.onBlur();
  t = await page.settle();
  assert.equal(inputById(t, 'muse-pref-start-time').props['aria-invalid'], true, 'shown after blur');
  assert.ok(nodes(t).find(n => n.props.id === 'muse-pref-start-time-error'));
  changeInput(inputById(t, 'muse-pref-start-time'), '07:2');
  t = await page.settle();
  assert.equal(nodes(t).find(n => n.props.id === 'muse-pref-start-time-error'), undefined, 'hidden again while editing');
  assert.equal(saveButton(t).props.disabled, true);
  page.unmount();
});

test('While a time box is invalid the day bar and overnight note show the saved window, not the last draft', async () => {
  const {page, tree} = await minuteManage({start_hour: 22, end_hour: 6});
  const note = t => text(nodes(t).find(n => n.props.role === 'note') || {children: []});
  const bar = t => nodes(t).find(n => n.props.className === 'muse-day').children.map(c => c.props.style.left + '/' + c.props.style.width).join(' ');
  const savedBar = bar(tree);
  assert.equal(note(tree), 'Overnight: 22:00 tonight to 06:00 tomorrow.');
  changeInput(inputById(tree, 'muse-pref-start-time'), '23:00');
  let t = await page.settle();
  assert.equal(note(t), 'Overnight: 23:00 tonight to 06:00 tomorrow.', 'a valid draft is previewed');
  changeInput(inputById(t, 'muse-pref-start-time'), '');
  t = await page.settle();
  assert.equal(note(t), 'Overnight: 22:00 tonight to 06:00 tomorrow.', 'not the stale 23:00 draft');
  assert.equal(bar(t), savedBar);
  page.unmount();
});

test('Add command and Add read tool move focus to the first field of the form they open', async () => {
  const {page, tree} = await fenceManage(async () => ({}));
  await click(tree, 'Add command');
  let t = await page.settle();
  let focused = false;
  inputById(t, 'muse-fence-name').props.ref({focus: () => { focused = true; }});
  assert.ok(focused, 'command name field takes focus');
  await click(t, 'Add read tool');
  t = await page.settle();
  focused = false;
  inputById(t, 'muse-fence-tool').props.ref({focus: () => { focused = true; }});
  assert.ok(focused, 'tool name field takes focus');
  page.unmount();
});

test('Overnight note and summary show minutes', async () => {
  assert.equal(museSummaryText({start_hour: 7, start_minute: 30, end_hour: 22, end_minute: 0}, []).hours, '07:30–22:00');
  assert.equal(museSummaryText({start_hour: 22, start_minute: 30, end_hour: 22, end_minute: 30}, []).hours, 'at any hour');
  assert.equal(museRangeNote(22.5, 6.25), 'Overnight: 22:30 tonight to 06:15 tomorrow.');
  const {page, tree} = await minuteManage({start_hour: 22, start_minute: 30, end_hour: 6, end_minute: 15});
  assert.equal(text(nodes(tree).find(n => n.props.role === 'note')), 'Overnight: 22:30 tonight to 06:15 tomorrow.');
  page.unmount();
});

test('Idle switch state lines are screen-reader only and still say On or Off; Saved · On shows', async () => {
  const hold = deferred();
  const {page, tree} = await manageWith(async (path, scope, opts) => {
    if (path === '/preferences') { await hold.promise; return {preferences: featureData({drafts: true}, undefined, 'r2').preferences}; }
    return path === '/settings' ? featureData() : api()(path);
  });
  const line = t => nodes(nodes(t).find(n => n.tag === 'label' && nodes(n).includes(inputById(t, 'muse-feature-drafts')))).find(n => /muse-switch-state/.test(n.props.className || ''));
  assert.match(line(tree).props.className, /muse-quiet/);
  assert.equal(text(line(tree)), 'Off', 'kept for screen readers');
  assert.equal(line(tree).props['aria-live'], 'polite');
  inputById(tree, 'muse-feature-drafts').props.onChange({target: {checked: true}});
  let t = await page.settle();
  assert.doesNotMatch(line(t).props.className, /muse-quiet/, 'Saving… shows');
  hold.resolve();
  await flush();
  t = await page.settle();
  assert.match(text(line(t)), /Saved · On/);
  assert.doesNotMatch(line(t).props.className, /muse-quiet/);
  page.unmount();
});

test('Next brief sits inside the Daily brief row', async () => {
  const data = settingsFull({values: {brief: true}});
  data.next_brief = '2026-12-25T09:00:00+00:00';
  const {page, tree} = await manageWith(async path => path === '/settings' ? data : api()(path));
  const row = nodes(tree).find(n => n.props.className === 'muse-toggle-row' && nodes(n).includes(inputById(tree, 'muse-brief')));
  assert.match(text(row), /Next brief: /);
  page.unmount();
});

test('Keep background jobs read-only is a switch that is still a checkbox; Add buttons sit in their heading rows', async () => {
  const {page, tree} = await fenceManage(async () => ({}));
  const box = checkbox(tree, 'Keep background jobs read-only');
  assert.equal(box.props.role, 'switch');
  assert.equal(box.props.id, 'muse-fence-on');
  assert.ok(nodes(tree).some(n => n.props.className === 'muse-toggle-row' && nodes(n).includes(box)), 'a switch row');
  for (const label of ['Add command', 'Add read tool']) {
    const head = nodes(tree).find(n => n.props.className === 'muse-fence-head' && buttonIn(n, label));
    assert.ok(head, label + ' is in its heading row');
  }
  await click(tree, 'Add command');
  const t = await page.settle();
  assert.equal(buttonIn(t, 'Add command'), undefined, 'the open form replaces the button');
  page.unmount();
});

test('At-a-glance line shows the saved minutes: 07:30–22:15 from start_minute 30 and end_minute 15', async () => {
  const {page, tree} = await minuteManage({start_hour: 7, start_minute: 30, end_hour: 22, end_minute: 15});
  assert.match(text(manageCardByLabel(tree, 'Muse at a glance')), /Muse reaches you 07:30–22:15/);
  assert.equal(inputById(tree, 'muse-pref-start-time').props.value, '07:30');
  page.unmount();
});

// v0.9.8 Background model: a text row in the How much card, blank = the main model.
test('Background model: a plain-language row, blank saves null, spaces are refused, a provider needs a model', async () => {
  const schemas = {...deliverySchemas, background_model: {type: ['string', 'null'], maxLength: 200}, background_provider: {type: ['string', 'null'], maxLength: 200}};
  const puts = [];
  const base = settingsFull({values: {background_model: null, background_provider: null}, fields: schemas, writes: Object.keys(schemas)});
  const page = mount(async (path, scope, opts) => {
    if (path === '/preferences') { puts.push(opts.body); return {preferences: savedPrefs(base.preferences, opts.body, 'r2')}; }
    return path === '/settings' ? base : api()(path);
  }, null);
  let tree = await page.settle();
  await click(tree, 'Manage');
  tree = await page.settle();
  const box = inputById(tree, 'muse-pref-background_model');
  assert.ok(box, 'the row is there');
  assert.equal(box.props.placeholder, 'Same as chat');
  assert.equal(box.props.value, '');
  const row = nodes(tree).find(n => n.props.role === 'group' && n.props['aria-labelledby'] === 'muse-set-background_model');
  assert.match(text(row), /Background model.*routine background checks.*same model as your chat.*main model/);
  changeInput(box, 'two words');
  tree = await page.settle();
  assert.match(text(tree), /one word of at most 200 characters/);
  assert.ok(buttons(tree).find(n => text(n) === 'Save').props.disabled, 'Save is off while invalid');
  changeInput(inputById(tree, 'muse-pref-background_model'), 'bad\u0007id');
  tree = await page.settle();
  assert.match(text(tree), /one word of at most 200 characters/, 'a control character is refused like on the server');
  changeInput(inputById(tree, 'muse-pref-background_model'), '');
  changeInput(inputById(tree, 'muse-pref-background_provider'), 'openrouter');
  tree = await page.settle();
  assert.match(text(nodes(tree).find(n => n.props.role === 'group' && n.props['aria-labelledby'] === 'muse-set-background_model')),
    /Pick an openrouter model, or set the provider back to Same as chat\./, 'the error sits on the model row (1.0.30)');
  changeInput(inputById(tree, 'muse-pref-background_model'), ' vendor/small-model ');
  tree = await page.settle();
  await click(tree, 'Save');
  await page.settle();
  assert.deepEqual(puts, [{expected_revision: 'r1', background_model: 'vendor/small-model', background_provider: 'openrouter'}]);
  page.unmount();
});

test('Background model: clearing a saved model sends null; an old server without the field shows no row', async () => {
  const schemas = {...deliverySchemas, background_model: {type: ['string', 'null'], maxLength: 200}, background_provider: {type: ['string', 'null'], maxLength: 200}};
  const puts = [];
  const base = settingsFull({values: {background_model: 'vendor/small-model', background_provider: null}, fields: schemas, writes: Object.keys(schemas)});
  const page = mount(async (path, scope, opts) => {
    if (path === '/preferences') { puts.push(opts.body); return {preferences: savedPrefs(base.preferences, opts.body, 'r2')}; }
    return path === '/settings' ? base : api()(path);
  }, null);
  let tree = await page.settle();
  await click(tree, 'Manage');
  tree = await page.settle();
  assert.equal(inputById(tree, 'muse-pref-background_model').props.value, 'vendor/small-model');
  changeInput(inputById(tree, 'muse-pref-background_model'), '   ');
  tree = await page.settle();
  await click(tree, 'Save');
  await page.settle();
  assert.deepEqual(puts, [{expected_revision: 'r1', background_model: null}]);
  page.unmount();
  const old = mount(async path => path === '/settings' ? settingsFull() : api()(path), null);
  let t2 = await old.settle();
  await click(t2, 'Manage');
  t2 = await old.settle();
  assert.equal(inputById(t2, 'muse-pref-background_model'), undefined);
  old.unmount();
});

// v1.0.0 Daily token cap: a How much limit row after the background model, typed in millions, stored as raw tokens.
test('Daily token cap: after Background model, No limit / Up to, millions in the box, raw tokens saved', async () => {
  const schemas = {...deliverySchemas, background_model: {type: ['string', 'null'], maxLength: 200}, background_provider: {type: ['string', 'null'], maxLength: 200},
    token_daily_max: {type: ['integer', 'null'], minimum: 0, maximum: 10000000}};
  const puts = [];
  const base = settingsFull({values: {background_model: null, background_provider: null, token_daily_max: null}, fields: schemas, writes: Object.keys(schemas)});
  const page = mount(async (path, scope, opts) => {
    if (path === '/preferences') { puts.push(opts.body); return {preferences: savedPrefs(base.preferences, opts.body, 'r2')}; }
    return path === '/settings' ? base : api()(path);
  }, null);
  let tree = await page.settle();
  await click(tree, 'Manage');
  tree = await page.settle();
  const order = nodes(tree).filter(n => n.props.className === 'muse-set').map(n => n.props['aria-labelledby']);
  assert.equal(order.indexOf('muse-set-background_model'), order.indexOf('muse-set-background_provider') + 1, 'provider first, then the model (1.0.30)');
  assert.equal(order.indexOf('muse-set-token_daily_max'), order.indexOf('muse-set-background_model') + 1, 'right after Background model');
  const row = t => nodes(t).find(n => n.props.className === 'muse-set' && n.props['aria-labelledby'] === 'muse-set-token_daily_max');
  assert.match(text(row(tree)), /Daily token cap.*pause until midnight.*No limit to never pause.*Health warns/);
  assert.equal(text(nodes(row(tree)).find(n => n.props.className === 'muse-unit')), 'M tokens');
  assert.deepEqual(nodes(row(tree)).filter(n => n.props.role === 'radio').map(text), ['No limit', 'Up to'], '0 is no limit, so there is no Off');
  assert.equal(inputById(tree, 'muse-pref-token_daily_max').props.value, '');
  await radio(tree, 'Daily token cap', 'Up to').props.onClick();
  tree = await page.settle();
  assert.equal(inputById(tree, 'muse-pref-token_daily_max').props.value, '1', 'Up to starts at 1 M');
  await click(tree, 'Increase Daily token cap');
  tree = await page.settle();
  assert.equal(inputById(tree, 'muse-pref-token_daily_max').props.value, '2', '+ steps 1 M');
  changeInput(inputById(tree, 'muse-pref-token_daily_max'), '11');
  tree = await page.settle();
  assert.match(text(tree), /Daily token cap must be a number of millions between 0 and 10/);
  assert.ok(buttons(tree).find(n => text(n) === 'Save').props.disabled, 'Save is off while invalid');
  changeInput(inputById(tree, 'muse-pref-token_daily_max'), '0.0000004');
  tree = await page.settle();
  assert.match(text(tree), /Daily token cap must be a number of millions between 0 and 10/, 'a non-zero cap that rounds to 0 tokens (no limit) is refused');
  assert.ok(buttons(tree).find(n => text(n) === 'Save').props.disabled);
  for (const typed of ['.5', '5.']) {
    changeInput(inputById(tree, 'muse-pref-token_daily_max'), typed);
    tree = await page.settle();
    assert.ok(!/must be a number of millions/.test(text(tree)) && !buttons(tree).find(n => text(n) === 'Save').props.disabled, typed + ' is accepted');
  }
  changeInput(inputById(tree, 'muse-pref-token_daily_max'), '.5');
  tree = await page.settle();
  await click(tree, 'Save');
  await page.settle();
  assert.deepEqual(puts.pop(), {expected_revision: 'r1', token_daily_max: 500000}, '".5" saves 500,000');
  tree = await page.settle();
  changeInput(inputById(tree, 'muse-pref-token_daily_max'), '2.5');
  tree = await page.settle();
  await click(tree, 'Save');
  await page.settle();
  assert.deepEqual(puts, [{expected_revision: 'r2', token_daily_max: 2500000}], 'the second save carries the new revision');
  page.unmount();
  const saved = mount(async path => path === '/settings' ? settingsFull({values: {token_daily_max: 200}, fields: schemas, writes: Object.keys(schemas)}) : api()(path), null);
  let t2 = await saved.settle();
  await click(t2, 'Manage');
  t2 = await saved.settle();
  assert.equal(inputById(t2, 'muse-pref-token_daily_max').props.value, '0.0002', 'a small saved cap shows exactly and round-trips');
  saved.unmount();
});

// 1.0.30 model picker: provider select first, then the searchable model combobox, from GET /models (sample names).
const MODELS = {available: true, main: {provider: 'openrouter', model: 'deepseek-v4.1'}, providers: [
  {id: 'openrouter', label: 'OpenRouter', current: true, total: 312, models: ['deepseek-v4.1', 'deepseek-v4.1-flash', 'qwen-4-coder-flash', 'glm-5-air']},
  {id: 'opencode-go', label: 'OpenCode Go', current: false, total: 3, models: ['kimi-k3-turbo', 'glm-5-air', 'flash-lite']},
  {id: 'gone', label: 'Gone', current: false, total: 0, models: []}]};
const bgSchemas = {...deliverySchemas, background_model: {type: ['string', 'null'], maxLength: 200}, background_provider: {type: ['string', 'null'], maxLength: 200}};
async function pickerPage(values = {}, models = async () => MODELS) {
  const puts = [], gets = [];
  const base = settingsFull({values: {background_model: null, background_provider: null, ...values}, fields: bgSchemas, writes: Object.keys(bgSchemas)});
  const page = mount(async (path, scope, opts) => {
    if (path === '/preferences') { puts.push(opts.body); return {preferences: savedPrefs(base.preferences, opts.body, 'r2')}; }
    if (path === '/models') { gets.push([path, scope.profile, opts]); return models(); }
    return path === '/settings' ? base : api()(path);
  }, null);
  let tree = await page.settle();
  await click(tree, 'Manage');
  return {page, puts, gets, tree: await page.settle()};
}
const combo = tree => inputById(tree, 'muse-pref-background_model');
const key = (tree, k, extra = {}) => combo(tree).props.onKeyDown({key: k, altKey: false, isComposing: false, preventDefault() {}, ...extra});
const options = tree => { const list = nodes(tree).find(n => n.props.role === 'listbox'); return list ? nodes(list).filter(n => n.props.role === 'option') : []; };
const modelRow = tree => nodes(tree).find(n => n.props.role === 'group' && n.props['aria-labelledby'] === 'muse-set-background_model');

test('Model picker: provider select first from GET /models (profile, method GET), the combobox opens on the whole list', async () => {
  const {page, gets, tree: t0} = await pickerPage({background_model: 'deepseek-v4.1-flash'});
  let tree = t0;
  assert.deepEqual(gets, [['/models', 'p', {method: 'GET'}]], 'one GET with options, so the Dashboard addresses ?profile=X');
  const order = nodes(tree).filter(n => n.props.className === 'muse-set').map(n => n.props['aria-labelledby']);
  assert.equal(order.indexOf('muse-set-background_model'), order.indexOf('muse-set-background_provider') + 1);
  const select = nodes(tree).find(n => n.tag === 'select' && n.props.id === 'muse-pref-background_provider');
  assert.deepEqual(nodes(select).filter(n => n.tag === 'option').map(text), ['Same as chat (default)', 'OpenRouter (main)', 'OpenCode Go'], 'a provider with no models is left out');
  assert.equal(select.props.value, '');
  let box = combo(tree);
  assert.equal(box.props.role, 'combobox');
  assert.equal(box.props['aria-expanded'], false);
  assert.equal(box.props['aria-controls'], 'muse-model-list');
  assert.equal(box.props['aria-activedescendant'], undefined);
  assert.equal(box.props.placeholder, 'Same as chat');
  assert.equal(options(tree).length, 0, 'closed: no list');
  key(tree, 'ArrowDown');
  tree = await page.settle();
  box = combo(tree);
  assert.equal(box.props['aria-expanded'], true);
  const rows = options(tree);
  assert.deepEqual(rows.map(text), ['Same as chat (default)deepseek-v4.1 on openrouter', 'deepseek-v4.1Chat model', 'deepseek-v4.1-flash', 'qwen-4-coder-flash', 'glm-5-air'], 'the whole list even though the box has a value');
  assert.deepEqual(rows.map(n => n.props['aria-selected']), [false, false, true, false, false], 'the current value is selected');
  assert.equal(box.props['aria-activedescendant'], rows[2].props.id, 'and active');
  assert.ok(nodes(rows[2]).some(n => n.tag === 'svg'), 'with a tick');
  const list = nodes(tree).find(n => n.props.role === 'listbox');
  assert.equal(list.props['aria-label'], 'Models on OpenRouter');
  assert.ok(list.children.every(c => c.props.role === 'option'), 'the listbox holds only options');
  assert.match(text(modelRow(tree)), /Showing 4 of 312\. Type any id to use another\./);
  key(tree, 'ArrowDown'); tree = await page.settle();
  assert.equal(combo(tree).props['aria-activedescendant'], 'muse-model-opt-3');
  key(tree, 'Escape'); tree = await page.settle();
  assert.equal(combo(tree).props['aria-expanded'], false, 'Escape closes and keeps the text');
  assert.equal(combo(tree).props.value, 'deepseek-v4.1-flash');
  page.unmount();
});

test('Model picker: typing filters (substring, prefix first, bold match) and Enter picks the first row', async () => {
  const {page, puts, tree: t0} = await pickerPage();
  let tree = t0;
  changeInput(combo(tree), 'FLASH');
  tree = await page.settle();
  assert.deepEqual(options(tree).map(text), ['deepseek-v4.1-flash', 'qwen-4-coder-flash', 'Use “FLASH”Not in the list; Muse saves it as typed']);
  assert.equal(text(nodes(options(tree)[0]).find(n => n.tag === 'mark')), 'flash', 'the match is bold');
  assert.equal(combo(tree).props['aria-activedescendant'], 'muse-model-opt-0', 'the first row is active');
  changeInput(combo(tree), 'glm');
  tree = await page.settle();
  assert.deepEqual(options(tree).map(text), ['glm-5-air', 'Use “glm”Not in the list; Muse saves it as typed'], 'prefix matches first');
  key(tree, 'Enter'); tree = await page.settle();
  assert.equal(combo(tree).props.value, 'glm-5-air');
  assert.equal(combo(tree).props['aria-expanded'], false);
  await click(tree, 'Save'); await page.settle();
  assert.deepEqual(puts, [{expected_revision: 'r1', background_model: 'glm-5-air'}]);
  page.unmount();
});

test('Model picker: an id not in the list is saved as typed; Escape when closed restores the value', async () => {
  const {page, puts, tree: t0} = await pickerPage({background_model: 'glm-5-air'});
  let tree = t0;
  combo(tree).props.onFocus({target: {}});
  changeInput(combo(tree), 'acme/custom-coder-7b');
  tree = await page.settle();
  assert.match(text(modelRow(tree)), /No OpenRouter model matches “acme\/custom-coder-7b”\./);
  assert.deepEqual(options(tree).map(text), ['Use “acme/custom-coder-7b”Not in the list; Muse saves it as typed']);
  key(tree, 'Escape'); tree = await page.settle();
  assert.equal(combo(tree).props.value, 'acme/custom-coder-7b', 'open: Escape closes and keeps the text');
  key(tree, 'Escape'); tree = await page.settle();
  assert.equal(combo(tree).props.value, 'glm-5-air', 'closed: Escape puts back the value from focus');
  changeInput(combo(tree), 'acme/custom-coder-7b'); tree = await page.settle();
  key(tree, 'Enter'); tree = await page.settle();
  await click(tree, 'Save'); await page.settle();
  assert.deepEqual(puts, [{expected_revision: 'r1', background_model: 'acme/custom-coder-7b'}]);
  page.unmount();
});

test('Model picker: a provider change clears a model the new one does not offer, the error moves to the model row and Save waits', async () => {
  const {page, puts, tree: t0} = await pickerPage({background_model: 'deepseek-v4.1-flash'});
  let tree = t0;
  const select = t => nodes(t).find(n => n.tag === 'select' && n.props.id === 'muse-pref-background_provider');
  select(tree).props.onChange({target: {value: 'opencode-go'}});
  tree = await page.settle();
  assert.equal(combo(tree).props.value, '', 'an id from the old list is cleared');
  assert.equal(combo(tree).props.placeholder, 'Pick a model');
  assert.equal(combo(tree).props['aria-invalid'], true);
  assert.equal(combo(tree).props['aria-describedby'], 'muse-pref-background_model-error');
  assert.match(text(modelRow(tree)), /Pick an OpenCode Go model: deepseek-v4\.1-flash isn't in its list\. Or set the provider back to Same as chat\./);
  assert.ok(saveButton(tree).props.disabled, 'Save is off until a model is picked');
  key(tree, 'ArrowDown'); tree = await page.settle();
  assert.equal(nodes(options(tree)[0]).find(n => n.tag === 'small') && text(nodes(options(tree)[0]).find(n => n.tag === 'small')), 'also sets the provider back');
  assert.equal(combo(tree).props['aria-activedescendant'], 'muse-model-opt-1', 'a provider waiting for a model: the first model is active');
  key(tree, 'Enter'); tree = await page.settle();
  assert.equal(combo(tree).props.value, 'kimi-k3-turbo');
  assert.ok(!saveButton(tree).props.disabled);
  // a model both providers offer, and a typed id in neither list, are kept
  changeInput(combo(tree), 'glm-5-air'); tree = await page.settle();
  select(tree).props.onChange({target: {value: 'openrouter'}}); tree = await page.settle();
  assert.equal(combo(tree).props.value, 'glm-5-air');
  changeInput(combo(tree), 'my/own'); tree = await page.settle();
  select(tree).props.onChange({target: {value: 'opencode-go'}}); tree = await page.settle();
  assert.equal(combo(tree).props.value, 'my/own');
  await click(tree, 'Save'); await page.settle();
  assert.deepEqual(puts, [{expected_revision: 'r1', background_model: 'my/own', background_provider: 'opencode-go'}]);
  page.unmount();
});

test('Model picker: "Same as chat" resets the provider too; a saved provider that is not listed shows "(not signed in)"', async () => {
  const {page, puts, tree: t0} = await pickerPage({background_model: 'phi', background_provider: 'old-lab'});
  let tree = t0;
  const select = nodes(tree).find(n => n.tag === 'select' && n.props.id === 'muse-pref-background_provider');
  assert.deepEqual(nodes(select).filter(n => n.tag === 'option').map(text).slice(-1), ['old-lab (not signed in)']);
  assert.equal(select.props.value, 'old-lab');
  key(tree, 'ArrowDown'); tree = await page.settle();
  assert.equal(text(options(tree)[0]), 'Same as chat (default)also sets the provider back');
  options(tree)[0].props.onClick(); tree = await page.settle();
  assert.equal(combo(tree).props.value, '');
  assert.equal(nodes(tree).find(n => n.tag === 'select' && n.props.id === 'muse-pref-background_provider').props.value, '');
  await click(tree, 'Save'); await page.settle();
  assert.deepEqual(puts, [{expected_revision: 'r1', background_model: null, background_provider: null}]);
  page.unmount();
});

test('Model picker: a failed request falls back to text boxes with one hint; a 404 (older Muse) shows no hint; loading keeps the box usable', async () => {
  for (const [models, hint] of [[async () => { throw Object.assign(new Error('boom'), {status: 500}); }, true],
    [async () => { throw Object.assign(new Error('Not Found'), {status: 404}); }, false]]) {
    const {page, tree} = await pickerPage({}, models);
    assert.equal(nodes(tree).find(n => n.tag === 'select' && n.props.id === 'muse-pref-background_provider'), undefined);
    assert.equal(inputById(tree, 'muse-pref-background_provider').props.type, 'text');
    assert.equal(combo(tree).props.role, undefined, 'today\'s plain box');
    assert.equal(combo(tree).props['aria-describedby'], hint ? 'muse-pref-background_model-hint' : undefined);
    assert.equal(/Model list unavailable; type the id\./.test(text(modelRow(tree))), hint);
    assert.equal(nodes(tree).filter(n => n.tag === 'p' && /Model list unavailable/.test(text(n))).length, hint ? 1 : 0, 'one line, on the model row');
    page.unmount();
  }
  const held = deferred();
  const {page, puts, tree: t0} = await pickerPage({}, () => held.promise);
  let tree = t0;
  assert.equal(combo(tree).props.role, 'combobox');
  assert.deepEqual(nodes(nodes(tree).find(n => n.tag === 'select')).filter(n => n.tag === 'option').map(text), ['Same as chat (default)']);
  changeInput(combo(tree), 'vendor/small');
  tree = await page.settle();
  assert.match(text(modelRow(tree)), /Loading models from Hermes…/);
  assert.deepEqual(options(tree).map(text), ['Use “vendor/small”Saves it as typed']);
  key(tree, 'Enter'); tree = await page.settle();
  await click(tree, 'Save'); await page.settle();
  assert.deepEqual(puts, [{expected_revision: 'r1', background_model: 'vendor/small'}]);
  held.resolve(MODELS);
  page.unmount();
});

test('Model picker: available:false is asked once more after 3 s (box usable meanwhile); a second no falls back', async () => {
  for (const second of [MODELS, {available: false, providers: [], main: null}]) {
    let calls = 0;
    const {page, tree: t0} = await pickerPage({}, async () => ++calls === 1 ? {available: false, providers: [], main: null} : second);
    let tree = t0;
    assert.equal(calls, 1);
    assert.equal(combo(tree).props.role, 'combobox', 'still loading: the box works');
    await new Promise(resolve => setTimeout(resolve, 3100));
    tree = await page.settle();
    assert.equal(calls, 2, 'one retry, never more');
    assert.equal(nodes(tree).some(n => n.tag === 'select' && n.props.id === 'muse-pref-background_provider'), second.available === true);
    assert.equal(/Model list unavailable; type the id\./.test(text(modelRow(tree))), second.available === false);
    page.unmount();
  }
});

test('Model picker: an exact id ranks first even when the list has a longer match before it, so Enter saves what was typed', async () => {
  const listed = {...MODELS, providers: [{id: 'openrouter', label: 'OpenRouter', current: true, total: 3, models: ['gpt-4-turbo', 'gpt-4o', 'GPT-4']}]};
  const {page, puts, tree: t0} = await pickerPage({}, async () => listed);
  let tree = t0;
  changeInput(combo(tree), 'gpt-4');
  tree = await page.settle();
  assert.deepEqual(options(tree).map(text).slice(0, 3), ['GPT-4', 'gpt-4-turbo', 'gpt-4o'], 'case-insensitive exact match first, then Hermes order');
  key(tree, 'Enter'); tree = await page.settle();
  await click(tree, 'Save'); await page.settle();
  assert.deepEqual(puts, [{expected_revision: 'r1', background_model: 'GPT-4'}]);
  page.unmount();
});

test('Model picker: the open list keeps focus on any click (padding, notes, scrollbar), not only on rows', async () => {
  const {page, tree: t0} = await pickerPage({background_model: 'deepseek-v4.1-flash'});
  let tree = t0;
  key(tree, 'ArrowDown'); tree = await page.settle();
  let prevented = 0;
  nodes(tree).find(n => n.props.className === 'muse-combo-pop').props.onMouseDown({preventDefault() { prevented++; }});
  assert.equal(prevented, 1);
  page.unmount();
});

test('Dashboard request: an explicit GET goes to ?profile=X without selected_profile; plain reads keep selected_profile', async () => {
  const dist = read('../dashboard/dist/index.js');
  const urls = [];
  const request = new Function('SDK', dist.slice(dist.indexOf('function request('), dist.indexOf('const profileAdmin')) + 'return request;')(
    {fetchJSON: (url, opts) => { urls.push([url, opts && opts.method]); return Promise.resolve({}); }});
  await request('/models', {profile: 'work'}, {method: 'GET'});
  await request('/settings', {profile: 'work'});
  assert.deepEqual(urls, [['/api/plugins/hermes-muse/models?profile=work', 'GET'], ['/api/plugins/hermes-muse/settings?profile=default&selected_profile=work', undefined]]);
});

test('How much save bar ends at the right edge like the Briefing and permissions bars', () => {
  assert.match(source, /:is\([^)]*\.muse-delivery[^)]*\) \.muse-savebar\{justify-content:flex-end\}/);
});

// v0.9.8 WP3: Follow-ups sub-tab, plain why lines, the four new switches and the help text.
const FOLLOWUP_ROWS = () => [
  {ref: 'commitment:c1', kind: 'commitment', title: 'Call the bank', when: 1700000000, state: 'open', verbs: ['done', 'snooze', 'drop'],
    repeat_label: 'spaced review, step 2 of 4'},
  {ref: 'open_loop:l1', kind: 'open_loop', title: '', when: null, state: 'open', verbs: ['done', 'snooze', 'drop']},
  {ref: 'annual_date:d1', kind: 'annual_date', title: 'Sam: birthday', when: 1700006400, state: 'active', verbs: ['done', 'drop']},
  {ref: 'suggestion:s1', kind: 'suggestion', title: 'Book the dentist', when: null, state: 'pending', verbs: ['done', 'drop']},
  {ref: 'touch:h1', kind: 'touch', title: 'Keep in touch with Ana', when: 1700000000, state: 'overdue', verbs: ['done', 'snooze', 'drop']},
  {ref: 'decision:h2', kind: 'decision', title: 'Move to the new host', when: 1700000000, state: 'due', verbs: ['done', 'snooze', 'drop']},
  {ref: 'dated:x1', kind: 'dated', title: 'Trial ends: Music', when: 1700000000, state: 'upcoming', verbs: ['done', 'drop']},
];
function followupsApi(rows, onPost) {
  const calls = {gets: 0, posts: []};
  const request = async (path, scope, options) => {
    if (path === '/settings') return settingsWrites(['preferences']);
    if (path.startsWith('/followups/') && options) { calls.posts.push({path, body: options.body}); return onPost(path, options.body); }
    if (path.startsWith('/followups')) { calls.gets++; return {items: rows(), total: rows().length, next_cursor: null}; }
    return api()(path);
  };
  return {request, calls};
}
const followupRow = (tree, needle) => rowWith(tree, 'Follow-ups', needle);

test('Follow-ups: second Goals sub-tab after Calendar, one row per kind with plain labels, (untitled) and the spaced label', async () => {
  const {request, calls} = followupsApi(FOLLOWUP_ROWS, () => ({}));
  const page = mount(request, null);
  await page.settle();
  let tree = await goTo(page, 'Goals');
  const list = nodes(tree).find(n => n.props.role === 'tablist' && n.props['aria-label'] === 'Goals and reminders');
  assert.equal(text(nodes(list).filter(n => n.props.role === 'tab')[1]), 'Follow-ups 7', 'Follow-ups follows Calendar with its count');
  tree = await goTo(page, 'Follow-ups');
  assert.equal(calls.gets >= 1, true);
  assert.equal(rowsIn(tree, 'Follow-ups').length, 7);
  assert.match(text(followupRow(tree, 'Call the bank')), /Commitment · .* · spaced review, step 2 of 4/);
  const loop = followupRow(tree, '(untitled)');
  assert.ok(loop, 'a missing title shows (untitled)');
  assert.ok(!text(loop).includes('open_loop:l1'), 'never the ref');
  assert.match(text(loop), /Open loop/);
  for (const [needle, kind] of [['Sam: birthday', 'Date'], ['Book the dentist', 'Suggestion'], ['Ana', 'Keep in touch'],
    ['Move to the new host', 'Decision review'], ['Trial ends', 'Travel or renewal']])
    assert.match(text(followupRow(tree, needle)), new RegExp(kind), kind);
  const labels = needle => buttons(followupRow(tree, needle)).map(text);
  assert.deepEqual(labels('Call the bank'), ['Done', 'Snooze until tomorrow', 'Drop']);
  assert.deepEqual(labels('Sam: birthday'), ['Done', 'Drop'], 'only the verbs the row offers');
  assert.deepEqual(labels('Ana'), ['Talked', 'Snooze 1 week', 'Drop']);
  assert.deepEqual(labels('Move to the new host'), ['Still right', 'Snooze 30 days', 'Drop']);
  assert.deepEqual(labels('Book the dentist'), ['Yes', 'No']);
  assert.ok(buttonIn(followupRow(tree, 'Ana'), 'Talked: Keep in touch with Ana'), 'buttons name their row');
  page.unmount();
});

test('Follow-ups: empty list says so', async () => {
  const {request} = followupsApi(() => [], () => ({}));
  const page = mount(request, null);
  await page.settle();
  const tree = await goTo(page, 'Follow-ups');
  assert.match(text(manageCardByLabel(tree, 'Follow-ups')), /Nothing waiting on you/);
  page.unmount();
});

test('Follow-ups: Done keeps the row with a result line and Undo until undo_until; Undo posts verb undo and reloads', async () => {
  let rows = FOLLOWUP_ROWS();
  const {request, calls} = followupsApi(() => rows, (path, body) => {
    const now = Date.now() / 1000;
    if (body.verb === 'undo') return {result: 'applied', ref: 'commitment:c1', verb: 'undo', state: 'open', title: 'Call the bank'};
    rows = rows.filter(r => r.ref !== decodeURIComponent(path.slice('/followups/'.length)));  // the server list no longer has it
    if (body.verb === 'snooze') return {result: 'applied', ref: 'touch:h1', verb: 'snooze', state: 'overdue', title: 'Keep in touch with Ana',
      until: new Date(2030, 0, 2, 9, 0).getTime() / 1000, undo_until: now + 600};
    return {result: 'applied', ref: 'commitment:c1', verb: 'done', state: 'done', title: 'Call the bank', undo_until: now + 600};
  });
  const page = mount(request, null);
  await page.settle();
  let tree = await goTo(page, 'Follow-ups');
  await click(followupRow(tree, 'Call the bank'), 'Done');
  tree = await page.settle();
  assert.deepEqual(calls.posts.at(-1), {path: '/followups/commitment%3Ac1', body: {verb: 'done'}});
  let row = followupRow(tree, 'Call the bank');
  assert.ok(row, 'the row stays after Done');
  assert.ok(nodes(row).some(n => n.props.role === 'status' && text(n) === 'Done.'), 'one-line result');
  assert.deepEqual(buttons(row).map(text), ['Undo']);
  await click(followupRow(tree, 'Ana'), 'Snooze 1 week');
  tree = await page.settle();
  assert.match(text(followupRow(tree, 'Ana')), /Snoozed until Jan 2 09:00\./);
  const gets = calls.gets;
  await click(followupRow(tree, 'Call the bank'), 'Undo: Call the bank');
  tree = await page.settle();
  assert.deepEqual(calls.posts.at(-1).body, {verb: 'undo'});
  assert.ok(calls.gets > gets, 'Undo reloads the list');
  assert.equal(followupRow(tree, 'Call the bank'), undefined, 'the reloaded list decides the row');
  assert.ok(followupRow(tree, 'Ana'), 'a row still inside its Undo window stays across the reload');
  page.unmount();
});

test('Follow-ups: no Undo once undo_until has passed, nor for an unchanged result', async () => {
  const {request} = followupsApi(FOLLOWUP_ROWS, (path, body) => path.includes('c1')
    ? {result: 'applied', ref: 'commitment:c1', verb: 'drop', state: 'dropped', title: 'Call the bank', undo_until: Date.now() / 1000 - 1}
    : {result: 'unchanged', ref: 'annual_date:d1', verb: 'done', state: 'active', title: 'Sam: birthday'});
  const page = mount(request, null);
  await page.settle();
  let tree = await goTo(page, 'Follow-ups');
  await click(followupRow(tree, 'Call the bank'), 'Drop');
  tree = await page.settle();
  assert.match(text(followupRow(tree, 'Call the bank')), /Dropped\./);
  assert.deepEqual(buttons(followupRow(tree, 'Call the bank')), [], 'the Undo window is over');
  await click(followupRow(tree, 'Sam: birthday'), 'Done');
  tree = await page.settle();
  assert.match(text(followupRow(tree, 'Sam: birthday')), /No change\./);
  assert.deepEqual(buttons(followupRow(tree, 'Sam: birthday')), []);
  page.unmount();
});

test('Follow-ups: 409 and 404 show the error and reload; 400 shows it and keeps the list', async () => {
  for (const [status, reload] of [[409, true], [404, true], [400, false]]) {
    const {request, calls} = followupsApi(FOLLOWUP_ROWS, () => {
      throw Object.assign(new Error('x'), {status, detail: {code: 'invalid_argument', message: 'there is no change from the last 10 minutes to undo'}});
    });
    const page = mount(request, null);
    await page.settle();
    let tree = await goTo(page, 'Follow-ups');
    const gets = calls.gets;
    await click(followupRow(tree, 'Call the bank'), 'Done');
    tree = await page.settle();
    const alert = alerts(manageCardByLabel(tree, 'Follow-ups')).find(n => text(n).includes('Could not update the follow-up.'));
    assert.ok(alert, status + ': alert');
    assert.match(text(alert), /no change from the last 10 minutes/);
    assert.equal(calls.gets > gets, reload, status + ': reload');
    assert.deepEqual(buttons(followupRow(tree, 'Call the bank')).map(text), ['Done', 'Snooze until tomorrow', 'Drop'], 'the row is unchanged');
    page.unmount();
  }
});

test('Follow-ups: a failed load shows the card error with Retry', async () => {
  let fail = true;
  const {request} = followupsApi(() => { if (fail) throw new Error('offline'); return FOLLOWUP_ROWS(); }, () => ({}));
  const page = mount(request, null);
  await page.settle();
  let tree = await goTo(page, 'Follow-ups');
  assert.ok(alerts(tree).some(n => text(n).includes('Could not load follow-ups.')));
  fail = false;
  await click(manageCardByLabel(tree, 'Follow-ups'), 'Retry');
  tree = await page.settle();
  assert.equal(rowsIn(tree, 'Follow-ups').length, 7);
  page.unmount();
});

test('Plain why: Recent notices show why_line as a quiet line, and nothing when it is null', async () => {
  const base = {state: 'sent', kind: 'tell', priority: 'ordinary', topic: 'news', category: 'patrol', rateable: true, sent_at: 1700000000, rating: null};
  const rows = [{...base, id: 'notice-1', title: 'With why', why_line: 'Held for quiet hours until 07:30'},
    {...base, id: 'notice-2', title: 'Without why', why_line: null}];
  const request = async path => {
    if (path === '/settings') return settingsWrites(['preferences']);
    if (path.startsWith('/notices')) return {items: rows, total: 2, next_cursor: null, complete: true};
    if (path.startsWith('/commitments')) return {items: [], total: 0, next_cursor: null, complete: true};
    return api()(path);
  };
  const {page, tree} = await manageWith(request);
  const line = nodes(rowWith(tree, 'Recent notices', 'With why')).find(n => text(n) === 'Held for quiet hours until 07:30');
  assert.ok(line);
  assert.equal(line.props.className, 'muse-row-meta');
  assert.ok(!text(rowWith(tree, 'Recent notices', 'Without why')).includes('null'));
  page.unmount();
});

test('Plain why: the why panel lists lines oldest first and folds the raw fields under Details', async () => {
  const request = async path => {
    if (path.startsWith('/why/')) return {shell: {id: 'idea-1', kind: 'idea', state: 'active'}, events: [],
      lines: ['Drafted', 'Held for quiet hours until 07:30', 'Sent']};
    return api()(path);
  };
  const page = mount(request, null);
  let tree = await page.settle();
  click(tree, 'Ideas');
  tree = await page.settle();
  await click(tree, 'Why');
  tree = await page.settle();
  const box = nodes(tree).find(n => n.props.className === 'muse-why');
  const list = nodes(box).find(n => n.tag === 'ol');
  assert.deepEqual(list.children.map(text), ['Drafted', 'Held for quiet hours until 07:30', 'Sent']);
  const details = nodes(box).find(n => n.tag === 'details');
  assert.equal(text(nodes(details).find(n => n.tag === 'summary')), 'Details');
  assert.ok(text(details).includes('Entity'), 'raw fields under Details');
  page.unmount();
});

test('New switches: keep in touch, decision review, travel and renewals use the server description, only when listed', async () => {
  const NEW = {keep_in_touch: 'true nudges you at most once a day about a person page', decision_review: 'true asks at most once a day whether a decision still holds',
    travel: 'true lets the patrol note departures', renewals: 'true lets the patrol note trial ends'};
  for (const listed of [true, false]) {
    const data = featureData({}, ['brief', ...FEATURES, ...(listed ? Object.keys(NEW) : [])]);
    if (listed) for (const [name, description] of Object.entries(NEW)) { data.preferences.fields[name] = {type: 'boolean', description}; data.preferences.values[name] = name === 'travel'; }
    const puts = [];
    const {page, tree} = await manageWith(async (path, scope, opts) => {
      if (path === '/preferences') { puts.push(opts.body); return {preferences: data.preferences}; }
      return path === '/settings' ? data : api()(path);
    });
    for (const name of Object.keys(NEW)) {
      const box = inputById(tree, 'muse-feature-' + name);
      assert.equal(Boolean(box), listed, name);
      if (!listed) continue;
      assert.equal(box.props.role, 'switch');
      assert.equal(box.props.checked, name === 'travel');
      const desc = text(nodes(tree).find(n => n.props.id === box.props['aria-describedby']));
      assert.ok(desc.startsWith(NEW[name].slice(5, 6).toUpperCase() + NEW[name].slice(6)) && desc.endsWith('.'), desc);
      assert.equal(nodes(tree).some(n => n.props.id === 'muse-pref-' + name), false, 'never a number field');
    }
    if (listed) {
      assert.deepEqual(featureSwitches(tree).map(n => n.props.id.slice('muse-feature-'.length)).slice(-4), ['keep_in_touch', 'decision_review', 'travel', 'renewals']);
      inputById(tree, 'muse-feature-keep_in_touch').props.onChange({target: {checked: true}});
      await page.settle();
      assert.deepEqual(puts, [{expected_revision: 'r1', keep_in_touch: true}]);
    }
    page.unmount();
  }
});

test('Help card covers follow-ups, keep in touch, decision review, travel, renewals, spaced review and the background model', async () => {
  const page = mount(async () => { throw new Error('offline'); }, null);
  let tree = await page.settle();
  await click(tree, 'Manage');
  tree = await page.settle();
  const shown = text(manageCardByLabel(tree, 'What can Muse do?'));
  for (const part of ['Follow-ups', 'Done, Snooze or Drop', 'Undo for 10 minutes', '"1 done"', 'keep in touch', 'Cadence:', 'decision review',
    'Review:', 'travel and renewals', 'spaced review', 'background model'])
    assert.ok(shown.includes(part), part);
  page.unmount();
});

// v0.9.9 WP13: the Briefing group (new briefing* keys only), Brief me now and the checks editor.
const briefingSchemas = {...deliverySchemas, briefing: {type: 'boolean'}, briefing_time: {type: ['string', 'null']}, briefing_midday: {type: ['string', 'null']},
  briefing_evening: {type: ['string', 'null']}, briefing_days: {type: 'string', enum: ['daily', 'weekdays']}, briefing_live: {type: 'boolean'},
  briefing_all_clear: {type: 'boolean'}, briefing_weekly: {type: ['integer', 'null'], minimum: 0, maximum: 6}, calendar_guard: {type: 'boolean'},
  checks: {type: 'array', maxItems: 10}};
const briefingValues = {briefing: false, briefing_time: null, briefing_midday: null, briefing_evening: null, briefing_days: 'daily',
  briefing_live: true, briefing_all_clear: false, briefing_weekly: null, calendar_guard: false, checks: []};
async function briefingManage(values = {}, extra = {}) {
  const puts = [];
  let base = settingsFull({values: {...briefingValues, ...values}, fields: briefingSchemas, writes: Object.keys(briefingSchemas)});
  base = {...base, ...extra};
  const request = async (path, scope, opts) => {
    if (path === '/preferences') { puts.push(opts.body); base = {...base, preferences: savedPrefs(base.preferences, opts.body, 'r' + (puts.length + 1))}; return {preferences: base.preferences}; }
    if (path === '/settings') return base;
    return api()(path);
  };
  const {page, tree} = await manageWith(request);
  return {page, tree, puts};
}
const briefingCard = tree => manageCardByLabel(tree, 'Briefing');
const briefingSave = tree => buttons(briefingCard(tree)).find(b => text(b) === 'Save Briefing');

test('Briefing group replaces the Daily brief switch, writes only briefing* keys and keeps every briefing field out of How much', async () => {
  const {page, tree, puts} = await briefingManage({briefing: true}, {next_brief: '2026-12-25T08:00:00+01:00'});
  const card = briefingCard(tree);
  assert.ok(card, 'the Briefing group renders');
  assert.equal(inputById(tree, 'muse-brief'), undefined, 'no Daily brief switch next to it');
  assert.ok(nodes(manageCard(tree)).some(n => n.tag === 'nav' && text(n).includes('Briefing')), 'a jump link');
  assert.match(text(card), /Next Briefing: 2026-12-25 08:00/);
  for (const name of ['briefing_time', 'briefing_midday', 'briefing_evening', 'briefing_live', 'briefing_all_clear', 'calendar_guard'])
    assert.equal(inputById(tree, 'muse-' + name).props.role, 'switch', name);
  const much = manageCardByLabel(tree, 'Proactive delivery');
  assert.ok(!/Briefing (weekly|time|days)|Checks|Calendar guard/i.test(text(much)), 'no briefing or checks row in How much: ' + text(much));
  assert.equal(nodes(tree).filter(n => n.props.id === 'muse-pref-briefing_weekly' || n.props.id === 'muse-pref-checks-input').length, 0);
  assert.equal(inputById(tree, 'muse-briefing-time-clock'), undefined, 'a slot that is off shows no clock');
  inputById(tree, 'muse-briefing').props.onChange({target: {checked: false}});
  await page.settle();
  inputById(await page.settle(), 'muse-briefing_midday').props.onChange({target: {checked: true}});
  await page.settle();
  inputById(await page.settle(), 'muse-calendar_guard').props.onChange({target: {checked: true}});
  await page.settle();
  assert.deepEqual(puts, [{expected_revision: 'r1', briefing: false}, {expected_revision: 'r2', briefing_midday: '13:00'}, {expected_revision: 'r3', calendar_guard: true}],
    'switches save right away, and only the new keys');
  const after = await page.settle();
  assert.equal(inputById(after, 'muse-briefing_midday-clock').props.value, '13:00', 'the switched-on slot shows its clock');
  assert.equal(inputById(after, 'muse-briefing_midday-clock').props.type, 'time');
  assert.equal(inputById(after, 'muse-briefing_midday-clock').props.step, 900);
  inputById(after, 'muse-briefing_midday').props.onChange({target: {checked: false}});
  await page.settle();
  assert.deepEqual(puts.at(-1), {expected_revision: 'r4', briefing_midday: null}, 'off writes null');
  page.unmount();
});

test('Briefing slot switch: an outside usual time starts at the waking window; a Muse without the Briefing keeps Daily brief', async () => {
  const early = await briefingManage({start_hour: 14, end_hour: 22});
  inputById(early.tree, 'muse-briefing_midday').props.onChange({target: {checked: true}});
  await early.page.settle();
  assert.deepEqual(early.puts, [{expected_revision: 'r1', briefing_midday: '14:00'}], '13:00 is outside 14–22, so the window start');
  early.page.unmount();
  const old = await manageWith(async path => path === '/settings' ? settingsFull() : api()(path));
  assert.equal(briefingCard(old.tree), undefined);
  assert.ok(inputById(old.tree, 'muse-brief'), 'an older Muse keeps its Daily brief switch');
  old.page.unmount();
});

test('Briefing times, days and weekly plan save with one button; bad and outside times show the server\'s rule and block Save', async () => {
  const {page, puts} = await briefingManage({briefing: true, briefing_time: '08:00', briefing_evening: '20:30'});
  let tree = await page.settle();
  assert.equal(briefingSave(tree).props.disabled, true, 'nothing to save yet');
  click(briefingCard(tree), 'Morning time 15 minutes later');
  tree = await page.settle();
  assert.equal(inputById(tree, 'muse-briefing_time-clock').props.value, '08:15');
  changeInput(inputById(tree, 'muse-briefing_time-clock'), '08:10');
  tree = await page.settle();
  assert.equal(inputById(tree, 'muse-briefing_time-clock').props['aria-invalid'], true);
  assert.match(text(briefingCard(tree)), /Use HH:MM in 15-minute steps, for example 07:30\./);
  assert.equal(briefingSave(tree).props.disabled, true);
  changeInput(inputById(tree, 'muse-briefing_time-clock'), '07:00');
  tree = await page.settle();
  assert.match(text(briefingCard(tree)), /07:00 is outside the waking window 09:00 to 22:00; move the time or the window\./);
  assert.equal(briefingSave(tree).props.disabled, true);
  changeInput(inputById(tree, 'muse-briefing_time-clock'), '9:30');
  tree = await page.settle();
  click(briefingCard(tree), 'Evening time 15 minutes earlier');
  tree = await page.settle();
  click(briefingCard(tree), 'Weekdays');
  tree = await page.settle();
  nodes(tree).find(n => n.props.id === 'muse-briefing-weekly').props.onChange({target: {value: '0'}});
  tree = await page.settle();
  assert.equal(alerts(briefingCard(tree)).length, 0);
  assert.ok(nodes(briefingCard(tree)).some(n => n.props.role === 'status' && text(n) === 'Unsaved Briefing changes'));
  click(briefingCard(tree), 'Save Briefing');
  tree = await page.settle();
  assert.deepEqual(puts, [{expected_revision: 'r1', briefing_time: '09:30', briefing_evening: '20:15', briefing_days: 'weekdays', briefing_weekly: 0}]);
  assert.equal(briefingSave(tree).props.disabled, true, 'saved values are the new baseline');
  assert.equal(inputById(tree, 'muse-briefing_time-clock').props.value, '09:30');
  page.unmount();
});

test('Briefing drafts: the outside-window rule applies only while the Briefing is on, a switch save keeps the draft, Discard drops it', async () => {
  const {page, puts} = await briefingManage({briefing_time: '08:00'});
  let tree = await page.settle();
  changeInput(inputById(tree, 'muse-briefing_time-clock'), '07:00');
  tree = await page.settle();
  assert.equal(alerts(briefingCard(tree)).length, 0, 'the server accepts any slot time while the Briefing is off');
  inputById(tree, 'muse-calendar_guard').props.onChange({target: {checked: true}});
  tree = await page.settle();
  assert.equal(inputById(tree, 'muse-briefing_time-clock').props.value, '07:00', 'a switch save keeps the unsaved time');
  click(briefingCard(tree), 'Save Briefing');
  await page.settle();
  assert.deepEqual(puts, [{expected_revision: 'r1', calendar_guard: true}, {expected_revision: 'r2', briefing_time: '07:00'}]);
  click(briefingCard(await page.settle()), 'Weekdays');
  tree = await page.settle();
  click(briefingCard(tree), 'Discard Briefing changes');
  tree = await page.settle();
  assert.equal(nodes(briefingCard(tree)).find(n => n.props.role === 'radio' && text(n) === 'Every day').props['aria-checked'], true);
  assert.equal(puts.length, 2);
  page.unmount();
});

const checksCatalog = {...fenceCatalog, reads: ['himalaya.account.list', 'reminders.status']};
async function checksManage(values = {}) {
  const puts = [];
  const schemas = {...fenceSchemas, checks: {type: 'array', maxItems: 10}};
  const base = settingsFull({values: {...fenceValues, checks: [], ...values}, fields: schemas, writes: Object.keys(schemas)});
  const request = async (path, scope, opts) => {
    if (path === '/preferences') { puts.push(opts.body); return {preferences: savedPrefs(base.preferences, opts.body, 'r2')}; }
    if (path === '/settings') return {...base, fence: checksCatalog};
    return api()(path);
  };
  const {page, tree} = await manageWith(request);
  return {page, tree, puts};
}
const fenceCard = tree => manageCardByLabel(tree, 'Background job permissions');
const checkRow = (tree, name) => nodes(nodes(fenceCard(tree)).find(n => n.tag === 'ul' && n.props['aria-label'] === 'Checks')).find(n => n.tag === 'li' && text(n).includes(name));
const checkError = tree => text(alerts(fenceCard(tree)).at(-1) || {children: []});

test('Checks editor: add with the server\'s rules, a select of the allowed reads, then Save permissions writes checks', async () => {
  const {page, puts} = await checksManage();
  let tree = await page.settle();
  assert.match(text(fenceCard(tree)), /No checks\./);
  click(fenceCard(tree), 'Add check');
  tree = await page.settle();
  const select = nodes(tree).find(n => n.props.id === 'muse-fence-check-how');
  assert.equal(select.tag, 'select');
  assert.deepEqual(nodes(select).filter(n => n.tag === 'option').map(n => n.props.value), ['', 'himalaya.account.list', 'reminders.status']);
  for (const [field, value, error] of [
    ['muse-fence-check-name', 'Disk Root', /Name must be 1-40 characters of a-z, 0-9, -\./],
    ['muse-fence-check-name', 'disk-root', /Choose a read the patrol may use/],
  ]) {
    tree = await fill(page, field, value);
    click(fenceCard(tree), 'Add to checks');
    tree = await page.settle();
    assert.match(checkError(tree), error);
  }
  nodes(tree).find(n => n.props.id === 'muse-fence-check-how').props.onChange({target: {value: 'reminders.status'}});
  for (const [field, value, error] of [
    ['muse-fence-check-every', '0', /Every must be a whole number of hours from 1 to 168\./],
    ['muse-fence-check-every', '6', null],
    ['muse-fence-check-above', 'lots', /Above must be a number, or empty for no limit\./],
  ]) {
    tree = await fill(page, field, value);
    if (!error) continue;
    click(fenceCard(tree), 'Add to checks');
    tree = await page.settle();
    assert.match(checkError(tree), error);
    assert.equal(inputById(tree, field).props['aria-invalid'], true);
  }
  tree = await fill(page, 'muse-fence-check-above', '80');
  tree = await fill(page, 'muse-fence-check-hint', 'percent used on /');
  click(fenceCard(tree), 'Add to checks');
  tree = await page.settle();
  assert.match(text(checkRow(tree, 'disk-root')), /reminders\.status · every 6 h · above 80/);
  click(fenceCard(tree), 'Save permissions');
  await page.settle();
  assert.deepEqual(puts, [{expected_revision: 'r1', checks: [{name: 'disk-root', how: 'reminders.status', hint: 'percent used on /', every_hours: 6, above: 80, below: null}]}]);
  page.unmount();
});

test('Checks editor: edit, a used name, remove, a withdrawn read and the 10-check limit', async () => {
  const two = [{name: 'disk-root', how: 'reminders.status', every_hours: 24, above: 90}, {name: 'backup-age', how: 'gone.read', below: 1}];
  const {page, puts} = await checksManage({checks: two});
  let tree = await page.settle();
  assert.match(text(checkRow(tree, 'backup-age')), /below 1 · its read is not allowed now, so it is skipped/);
  click(fenceCard(tree), 'Edit check backup-age');
  tree = await page.settle();
  assert.ok(nodes(nodes(tree).find(n => n.props.id === 'muse-fence-check-how')).some(n => n.tag === 'option' && n.props.value === 'gone.read'), 'its current read stays choosable');
  tree = await fill(page, 'muse-fence-check-name', 'disk-root');
  click(fenceCard(tree), 'Update check');
  tree = await page.settle();
  assert.match(checkError(tree), /disk-root is used twice/);
  tree = await fill(page, 'muse-fence-check-name', 'backup-age');
  tree = await fill(page, 'muse-fence-check-below', '');
  click(fenceCard(tree), 'Update check');
  tree = await page.settle();
  click(fenceCard(tree), 'Remove check disk-root');
  tree = await page.settle();
  click(fenceCard(tree), 'Save permissions');
  await page.settle();
  assert.deepEqual(puts, [{expected_revision: 'r1', checks: [{name: 'backup-age', how: 'gone.read', hint: '', every_hours: 24, above: null, below: null}]}]);
  page.unmount();
  const full = await checksManage({checks: Array.from({length: 10}, (_, i) => ({name: 'c' + i, how: 'reminders.status'}))});
  assert.equal(buttonIn(fenceCard(full.tree), 'Add check').props.disabled, true, 'at most 10');
  full.page.unmount();
});

// v1.0.1 D47: Cancel goal on the goal page, with a confirm and a 10-minute Undo.
async function openGoal(status, onPost, extra = {}) {
  const base = api({goals: [{id: 'ship-it', title: 'Ship it', status}]});
  const posts = [], bodies = [];
  const request = async (path, scope, options) => {
    if (options && path.startsWith('/goals/ship-it/')) { posts.push(path); bodies.push(options.body); return onPost(path); }
    if (path.startsWith('/goals/ship-it')) return {kind: 'goal', id: 'ship-it', revision: 'r1', metadata: {title: 'Ship it', status, ...extra}, body: 'body', next_offset: null};
    return base(path);
  };
  const page = mount(request, null);
  let tree = await goTo(page, 'Goals');
  await buttons(tree).find(b => b.props.className === 'muse-row' && text(b).includes('Ship it')).props.onClick();
  return {page, posts, bodies, tree: await page.settle()};
}
const labels = tree => buttons(tree).map(text);

test('Cancel goal: an open goal has Cancel goal (no more "in chat"); Confirm explains and Keep goal backs out without a request', async () => {
  const {page, posts, tree: first} = await openGoal('active', () => ({}));
  assert.ok(labels(first).includes('Cancel goal') && labels(first).includes('Discuss or change this goal'));
  assert.ok(!labels(first).includes('Cancel goal in chat'));
  await click(first, 'Cancel goal');
  let tree = await page.settle();
  const box = nodes(tree).find(n => n.props.className === 'muse-confirm');
  assert.match(text(box), /Muse stops checking it, withdraws its unsent questions and stops its watches/);
  assert.deepEqual(buttons(box).map(text), ['Cancel goal', 'Keep goal']);
  await click(tree, 'Keep goal');
  tree = await page.settle();
  assert.equal(nodes(tree).find(n => n.props.className === 'muse-confirm'), undefined);
  assert.equal(posts.length, 0);
  page.unmount();
});

test('Cancel goal: confirming posts /cancel, shows "Goal cancelled." with Undo, and Undo posts /reopen', async () => {
  const {page, posts, tree: first} = await openGoal('active', path => path.endsWith('/cancel') ? {result: 'cancelled', id: 'ship-it', undo_until: Date.now() / 1000 + 600} : {result: 'reopened', id: 'ship-it'});
  await click(first, 'Cancel goal');
  let tree = await page.settle();
  await click(nodes(tree).find(n => n.props.className === 'muse-confirm'), 'Cancel goal');
  tree = await page.settle();
  assert.deepEqual(posts, ['/goals/ship-it/cancel']);
  assert.ok(nodes(tree).some(n => n.props.role === 'status' && text(n) === 'Goal cancelled.'));
  assert.ok(labels(tree).includes('Undo') && !labels(tree).includes('Cancel goal'), 'Undo replaces Cancel goal; the badge says Cancelled');
  assert.ok(nodes(tree).some(n => n.props.className?.startsWith('muse-badge') && text(n) === 'Cancelled'));
  await click(tree, 'Undo cancelling goal: Ship it');
  tree = await page.settle();
  assert.deepEqual(posts, ['/goals/ship-it/cancel', '/goals/ship-it/reopen']);
  assert.ok(labels(tree).includes('Cancel goal') && !labels(tree).includes('Undo'));
  page.unmount();
});

test('Cancel goal: a refused cancel shows the alert and keeps the button; done and cancelled goals have no Cancel goal', async () => {
  const {page, tree: first} = await openGoal('active', () => { throw Object.assign(new Error('goal is done, not open'), {status: 409}); });
  await click(first, 'Cancel goal');
  let tree = await page.settle();
  await click(nodes(tree).find(n => n.props.className === 'muse-confirm'), 'Cancel goal');
  tree = await page.settle();
  assert.equal(alerts(tree).length, 1);
  assert.match(text(alerts(tree)[0]), /Could not change the goal/);
  assert.ok(labels(tree).includes('Cancel goal'));
  page.unmount();
  for (const status of ['done', 'cancelled']) {
    const g = await openGoal(status, () => ({}));
    assert.ok(!labels(g.tree).some(l => l.startsWith('Cancel goal')), status + ' goals cannot be cancelled');
    g.page.unmount();
  }
});

test('Cancel goal: a goal waiting on the user (status active, waiting_user, or a status named waiting) can be cancelled too', async () => {
  for (const [status, extra] of [['active', {waiting_user: true}], ['waiting', {}]]) {
    const g = await openGoal(status, () => ({}), extra);
    assert.ok(labels(g.tree).includes('Cancel goal'), JSON.stringify([status, extra]));
    g.page.unmount();
  }
});

// v1.0.2 D48: Mark done on the goal page asks what shows it is done, then offers the same 10-minute Undo.
const evidenceInput = tree => nodes(tree).find(n => n.tag === 'input' && n.props.id === 'muse-goal-evidence');
const donePanel = tree => nodes(tree).find(n => n.props.className === 'muse-confirm' && n.props['aria-label'] === 'Mark this goal done');
const doneUndo = Date.now() / 1000 + 600;

test('Mark done: shown before Cancel goal on open goals only; the panel asks "What shows it\'s done?" and Mark done stays disabled until there is text', async () => {
  for (const [status, extra] of [['active', {}], ['waiting', {}], ['active', {waiting_user: true}]]) {
    const g = await openGoal(status, () => ({}), extra);
    const names = labels(g.tree);
    assert.ok(names.indexOf('Mark done') >= 0 && names.indexOf('Mark done') < names.indexOf('Cancel goal'), status);
    g.page.unmount();
  }
  for (const status of ['done', 'cancelled']) {
    const g = await openGoal(status, () => ({}));
    assert.ok(!labels(g.tree).includes('Mark done'), status + ' goals have no Mark done');
    g.page.unmount();
  }
  const {page, posts, tree: first} = await openGoal('active', () => ({}));
  await click(first, 'Mark done');
  let tree = await page.settle();
  const panel = donePanel(tree);
  assert.match(text(panel), /What shows it's done\?/);
  assert.equal(evidenceInput(tree).props.placeholder, 'A link, file, commit or one thing anyone can check');
  assert.deepEqual(buttons(panel).map(text), ['Mark done', 'Keep open']);
  assert.equal(buttons(panel)[0].props.disabled, true);
  changeInput(evidenceInput(tree), '   ');
  tree = await page.settle();
  assert.equal(buttons(donePanel(tree))[0].props.disabled, true, 'blank is not text');
  changeInput(evidenceInput(tree), 'commit abc123');
  tree = await page.settle();
  assert.equal(buttons(donePanel(tree))[0].props.disabled, false);
  await click(tree, 'Keep open');
  tree = await page.settle();
  assert.equal(donePanel(tree), undefined);
  assert.equal(posts.length, 0);
  page.unmount();
});

test('Mark done: confirming posts the trimmed evidence to /done, shows "Goal marked done." with Undo, and Undo posts /reopen', async () => {
  const {page, posts, bodies, tree: first} = await openGoal('active', path => path.endsWith('/done') ? {result: 'done', id: 'ship-it', undo_until: doneUndo} : {result: 'reopened', id: 'ship-it'});
  await click(first, 'Mark done');
  let tree = await page.settle();
  changeInput(evidenceInput(tree), '  commit abc123 ');
  tree = await page.settle();
  await click(donePanel(tree), 'Mark done');
  tree = await page.settle();
  assert.deepEqual(posts, ['/goals/ship-it/done']);
  assert.deepEqual(bodies, [{evidence: 'commit abc123'}]);
  assert.ok(nodes(tree).some(n => n.props.role === 'status' && text(n) === 'Goal marked done.'));
  assert.ok(labels(tree).includes('Undo') && !labels(tree).includes('Mark done') && !labels(tree).includes('Cancel goal'));
  assert.ok(nodes(tree).some(n => n.props.className?.startsWith('muse-badge') && text(n) === 'Done'));
  await click(tree, 'Undo marking goal done: Ship it');
  tree = await page.settle();
  assert.deepEqual(posts, ['/goals/ship-it/done', '/goals/ship-it/reopen']);
  assert.ok(labels(tree).includes('Mark done') && labels(tree).includes('Cancel goal') && !labels(tree).includes('Undo'));
  page.unmount();
});

test('Mark done: a refused write shows the alert and keeps the panel and the typed evidence; Cancel goal and Mark done never show both panels', async () => {
  const {page, tree: first} = await openGoal('active', () => { throw Object.assign(new Error('status=done needs evidence'), {status: 400}); });
  await click(first, 'Mark done');
  let tree = await page.settle();
  changeInput(evidenceInput(tree), 'a link');
  tree = await page.settle();
  await click(donePanel(tree), 'Mark done');
  tree = await page.settle();
  assert.equal(alerts(tree).length, 1);
  assert.match(text(alerts(tree)[0]), /Could not change the goal/);
  assert.equal(evidenceInput(tree).props.value, 'a link');
  await click(tree, 'Cancel goal');
  tree = await page.settle();
  assert.equal(donePanel(tree), undefined, 'opening the Cancel confirm closes the done panel');
  assert.ok(nodes(tree).some(n => n.props.className === 'muse-confirm' && n.props['aria-label'] === 'Confirm cancelling this goal'));
  await click(tree, 'Mark done');
  tree = await page.settle();
  assert.ok(donePanel(tree));
  assert.ok(!nodes(tree).some(n => n.props['aria-label'] === 'Confirm cancelling this goal'), 'opening the done panel closes the Cancel confirm');
  page.unmount();
});

// v1.0.1: the last two cancel-type buttons act directly.
function datesApi(onPost) {
  const posts = [];
  const request = async (path, scope, options) => {
    if (path === '/settings') return settingsWrites(['preferences']);
    if (options && path.startsWith('/followups/')) { posts.push([decodeURIComponent(path.slice('/followups/'.length)), options.body]); return onPost(options.body); }
    if (path.startsWith('/annual-dates')) return {items: [{id: 'annual_date:d1', label: 'Sam birthday', kind: 'birthday', month: 4, day: 2, state: 'active'}], total: 1, next_cursor: null, complete: true};
    return api()(path);
  };
  return {request, posts};
}

test('Annual dates: Remove asks first, Keep date backs out, Remove drops via /followups with Undo for 10 minutes', async () => {
  const {request, posts} = datesApi(body => body.verb === 'drop' ? {result: 'applied', verb: 'drop', undo_until: Date.now() / 1000 + 600} : {result: 'applied', verb: 'undo'});
  const page = mount(request, null);
  await page.settle();
  let tree = await goTo(page, 'Dates');
  await click(tree, 'Remove date: Sam birthday');
  tree = await page.settle();
  const box = nodes(tree).find(n => n.props.className === 'muse-confirm');
  assert.match(text(box), /Remove this date\? Muse stops reminding you about it\./);
  assert.deepEqual(buttons(box).map(text), ['Remove', 'Keep date']);
  await click(box, 'Keep date');
  tree = await page.settle();
  assert.equal(posts.length, 0);
  await click(tree, 'Remove date: Sam birthday');
  tree = await page.settle();
  await click(nodes(tree).find(n => n.props.className === 'muse-confirm'), 'Remove');
  tree = await page.settle();
  assert.deepEqual(posts, [['annual_date:d1', {verb: 'drop'}]]);
  assert.ok(nodes(tree).some(n => n.props.role === 'status' && text(n) === 'Removed.'));
  assert.ok(!buttons(tree).some(b => text(b) === 'Remove'), 'no second Remove while it is removed');
  await click(tree, 'Undo removing date: Sam birthday');
  tree = await page.settle();
  assert.deepEqual(posts.at(-1), ['annual_date:d1', {verb: 'undo'}]);
  assert.ok(buttonIn(tree, 'Remove date: Sam birthday') && !buttons(tree).some(b => text(b) === 'Undo'));
  page.unmount();
});

test('Annual dates: a refused Remove shows the alert and keeps the Remove button', async () => {
  const {request} = datesApi(() => { throw Object.assign(new Error('annual date is removed, not active'), {status: 409}); });
  const page = mount(request, null);
  await page.settle();
  let tree = await goTo(page, 'Dates');
  await click(tree, 'Remove date: Sam birthday');
  tree = await page.settle();
  await click(nodes(tree).find(n => n.props.className === 'muse-confirm'), 'Remove');
  tree = await page.settle();
  assert.match(text(alerts(tree)[0]), /Could not change this date/);
  assert.ok(buttonIn(tree, 'Remove date: Sam birthday'));
  page.unmount();
});

test('Findings: Dismiss posts /findings/{id}/dismiss and drops the row; a refusal shows the alert; the chat buttons stay', async () => {
  for (const fail of [false, true]) {
    const posts = [], base = api();
    const request = async (path, scope, options) => {
      if (options && path.startsWith('/findings/')) { posts.push(path); if (fail) throw Object.assign(new Error('finding is resolved, cannot be dismissed'), {status: 409}); return {result: 'dismissed', id: 'finding-1', state: 'dismissed'}; }
      return base(path);
    };
    const page = mount(request, null);
    let tree = await page.settle();
    click(tree, 'Findings');
    tree = await page.settle();
    assert.ok(!buttons(tree).some(b => text(b) === 'Dismiss in chat'));
    for (const l of ['Mark useful in chat', 'Discuss in chat']) assert.ok(buttons(tree).some(b => text(b) === l), l);
    await click(tree, 'Dismiss finding: Claimed it was sent without sending');
    tree = await page.settle();
    assert.deepEqual(posts, ['/findings/finding-1/dismiss']);
    if (fail) assert.match(text(alerts(tree)[0]), /Could not dismiss this finding/);
    else assert.ok(!text(tree).includes('Claimed it was sent without sending'), 'the row is gone');
    page.unmount();
  }
});

// Calendar sub-tab (1.0.4): rendered from a mocked GET /calendar; every write goes through an existing route.
const CAL_ITEMS = [
  {id: 'goal:ship-report', kind: 'goal', group: 'goals', ref: 'ship-report', title: 'Ship the report', date: '2026-11-20', time: null, state: 'active', overdue: true, actions: ['done', 'cancel', 'open']},
  {id: 'c1', kind: 'reminder', group: 'reminders', ref: 'c1', title: 'Call the bank', date: '2026-12-26', time: '10:00', state: 'open', overdue: false, actions: ['done', 'snooze', 'drop'], series: false},
  {id: 's1', kind: 'subscription', group: 'money', ref: 's1', title: 'Netflix', date: '2026-12-28', time: null, state: 'active', overdue: false, actions: [],
    amount: '17.99', amount_minor: 1799, currency: 'USD', price: 'USD 17.99', paid: false, logo: 'netflix', color: null, category: 'Video'},
  {id: 'r1', kind: 'renewal', group: 'reminders', ref: 'r1', title: 'Google One', date: '2026-12-28', time: null, state: 'open', overdue: false, actions: ['done', 'drop', 'track'],
    renewal: true, says: 'Renews', logo: 'google', track: {name: 'Google One', next_date: '2026-12-28'}},
  {id: 'd1', kind: 'date', group: 'reminders', ref: 'd1', title: 'Sam birthday', date: '2026-12-30', time: null, state: 'active', overdue: false, actions: ['drop'], date_kind: 'birthday'},
  {id: 's2', kind: 'subscription', group: 'money', ref: 's2', title: 'Spotify', date: '2026-12-03', time: null, state: 'active', overdue: false, actions: [],
    amount: '11.99', amount_minor: 1199, currency: 'USD', price: 'USD 11.99', paid: true, logo: 'spotify', color: null, category: 'Music'},
];
const CAL = {month: '2026-12', today: '2026-12-24', current: true, label: 'Remaining this month', totals: [{currency: 'USD', minor: 1799, text: 'USD 17.99'}],
  monthly_equivalent: [{currency: 'USD', minor: 2998, text: 'USD 29.98'}], items: CAL_ITEMS, upcoming: ['goal:ship-report', 'c1', 's1', 'r1', 'd1'], empty: false};
const CAL_JAN = {...CAL, month: '2027-01', current: false, label: 'Due in January', totals: [{currency: 'USD', minor: 2998, text: 'USD 29.98'}], items: [], upcoming: []};
const SUB_ROWS = [
  {id: 's1', state: 'active', logo: 'netflix', amount: '17.99', name: 'Netflix', amount_minor: 1799, currency: 'USD', interval_count: 1, interval_unit: 'month', category: 'Video',
    color: null, payment_label: null, notes: null, auto_renew: true, heads_up_days: 7, source: 'dashboard', price: 'USD 17.99', every: 'every month', next: '2026-12-28'},
  {id: 's3', state: 'paused', logo: null, amount: '4.00', name: 'Zine club', amount_minor: 400, currency: 'USD', interval_count: 3, interval_unit: 'month', category: null,
    color: '#0e8e80', payment_label: null, notes: null, auto_renew: true, heads_up_days: 7, source: 'dashboard', price: 'USD 4.00'},
];
const SUB_SUMMARY = {today: '2026-12-24', month: '2026-12', label: 'Remaining this month', totals: CAL.totals, monthly_equivalent: CAL.monthly_equivalent,
  next_renewal: {id: 's1', name: 'Netflix', date: '2026-12-28', text: 'USD 17.99'},
  next_12_months: Array.from({length: 12}, (_, i) => ({month: (i < 1 ? '2026-12' : '2027-' + String(i).padStart(2, '0')), totals: [{currency: 'USD', minor: 1799 + i, text: 'USD ' + ((1799 + i) / 100).toFixed(2)}]})),
  upcoming: [], active: 1};
const LOGOS = {source: 'simple-icons', aliases: {}, icons: {netflix: {hex: 'E50914', path: 'M0 0h24v24H0z'}, spotify: {hex: '1ED760', path: 'M0 0h24v24H0z'}, google: {hex: '4285F4', path: 'M0 0h24v24H0z'}},
  picks: [{name: 'Netflix', category: 'Video', slug: 'netflix'}, {name: 'Spotify', category: 'Music', slug: 'spotify'}]};
function calApi({calendar = () => CAL, onPost = () => ({result: 'applied'}), settings = settingsWrites(['preferences']), follow = []} = {}) {
  const calls = {gets: [], posts: []};
  const request = async (path, scope, options) => {
    if (options && options.method) { calls.posts.push({path, body: options.body, method: options.method}); return onPost(path, options.body); }
    calls.gets.push(path);
    if (path.startsWith('/calendar')) return calendar(path);
    if (path === '/logos.json') return LOGOS;
    if (path === '/subscriptions') return {items: SUB_ROWS, summary: SUB_SUMMARY};
    if (path === '/settings') return settings;
    if (path.startsWith('/followups')) return {items: follow, total: follow.length, next_cursor: null};
    return api()(path);
  };
  return {request, calls};
}
const mountWithDownload = (request, download) => mount(request, null, undefined, null, (React, useScope) => makeMusePage(React, useScope, request, null, null, download));
const calSection = tree => nodes(tree).find(n => n.tag === 'section' && n.props['aria-label'] === 'Calendar');
const calUpcoming = tree => nodes(nodes(tree).find(n => n.props['aria-label'] === 'Upcoming items') || {children: []}).filter(n => n.props.className === 'muse-cal-t').map(text);
const calDialog = tree => nodes(tree).find(n => n.tag === 'dialog');
const calShow = tree => nodes(tree).find(n => n.props.role === 'radiogroup' && n.props['aria-label'] === 'Show');
// An Upcoming or day-sheet row, by its title.
const calOpenRow = (scope, title) => buttons(scope).find(b => b.props.className === 'muse-cal-it' && text(nodes(b).find(n => n.props.className === 'muse-cal-t')) === title).props.onClick();
const cellFor = (tree, start) => buttons(calSection(tree)).find(b => (b.props['aria-label'] || '').startsWith(start));

test('Calendar: the Planner tab (no badge) opens on its first sub-tab, Calendar, and renders the total, cells and Upcoming from GET /calendar', async () => {
  const {request, calls} = calApi();
  const page = mount(request, null);
  let tree = await page.settle();
  assert.ok(!calls.gets.some(p => p.startsWith('/calendar')), 'the calendar loads only when opened');
  const top = buttons(tree).find(b => b.props.className === 'muse-tab' && b.props['aria-label'] === 'Planner');
  assert.equal(text(top), 'Planner', 'Planner shows no count badge; its sub-tabs count their own lists');
  await click(tree, 'Planner');
  tree = await page.settle();
  const tabs = nodes(nodes(tree).find(n => n.props['aria-label'] === 'Goals and reminders')).filter(n => n.props.role === 'tab');
  assert.equal(text(tabs[0]), 'Calendar');
  assert.equal(tabs[0].props['aria-selected'], true, 'Planner opens on the Calendar (1.0.7)');
  assert.deepEqual(calls.gets.filter(p => p.startsWith('/calendar') || p === '/logos.json'), ['/calendar', '/logos.json']);
  const cal = calSection(tree);
  assert.equal(text(nodes(cal).find(n => n.props.className === 'muse-cal-amount')), '$17.99');
  assert.equal(text(nodes(cal).find(n => n.props.className === 'muse-cal-label')), 'Remaining this month');
  assert.equal(text(nodes(cal).find(n => n.props.className === 'muse-sr')), 'Remaining this month: $17.99', 'the total is announced');
  assert.equal(text(nodes(cal).find(n => n.tag === 'h2')), 'December 2026');
  assert.ok(!text(cal).includes('sample'), 'nothing is marked as sample');
  // Cells: a busy day names its first item and how many more; today is the current date.
  assert.equal(cellFor(tree, 'Monday, December 28').props['aria-label'], 'Monday, December 28: Netflix, $17.99, and 1 more');
  assert.equal(cellFor(tree, 'Thursday, December 3').props['aria-label'], 'Thursday, December 3: Spotify, $11.99, renewed');
  assert.ok(nodes(cal).some(n => n.props.className === 'muse-cal-cell muse-cal-today' && n.props['aria-current'] === 'date'));
  assert.ok(nodes(cal).some(n => n.props.className === 'muse-cal-tile logo' && n.props.style['--c'] === '#E50914'), 'Netflix shows its logo');
  assert.equal(nodes(cal).filter(n => n.props.role === 'row').length, 6, 'weekday row and five weeks');
  // Upcoming keeps the server order: the overdue goal first, in red.
  assert.deepEqual(calUpcoming(tree), ['Ship the report', 'Call the bank', 'Netflix', 'Google One', 'Sam birthday']);
  assert.ok(nodes(cal).some(n => n.props.className === 'muse-cal-v over' && text(n) === 'Overdue'));
  page.unmount();
});

test('Calendar: a service with no bundled logo shows its fetched icon (decorative img), and a failed load or a missing file is the letter tile', async () => {
  const FETCHED = {id: 's9', kind: 'subscription', group: 'money', ref: 's9', title: 'Hulu', date: '2026-12-29', time: null, state: 'active', overdue: false, actions: [],
    amount: '9.99', amount_minor: 999, currency: 'USD', price: 'USD 9.99', paid: false, logo: null, logo_file: 'c4fc05d048d93c01.png', color: null, category: null};
  const GONE = {...FETCHED, id: 's10', ref: 's10', title: 'Slack', date: '2026-12-31', logo_file: '03caecac84f7d4f0.png'};
  const asked = [];
  const base = calApi({calendar: () => ({...CAL, items: [...CAL_ITEMS, FETCHED, GONE], upcoming: [...CAL.upcoming, 's9', 's10']})});
  const request = async (path, scope, options) => {
    if (path.startsWith('/logos/')) {
      asked.push(path);
      if (path.includes('03caecac')) throw new Error('404');
      return {type: 'image/png', data: 'AAAA'};
    }
    return base.request(path, scope, options);
  };
  const page = mount(request, null);
  let tree = await goTo(page, 'Calendar');
  tree = await page.settle();
  assert.deepEqual(asked.sort(), ['/logos/03caecac84f7d4f0.png?encoding=base64', '/logos/c4fc05d048d93c01.png?encoding=base64'], 'each icon is asked once');
  const pics = nodes(calSection(tree)).filter(n => n.props.className === 'muse-cal-tile pic');
  assert.ok(pics.length > 0 && pics.every(n => n.props['aria-hidden'] === 'true'), 'the icon tile is decorative');
  const img = nodes(pics[0]).find(n => n.tag === 'img');
  assert.equal(img.props.src, 'data:image/png;base64,AAAA');
  assert.equal(img.props.alt, '', 'the row names the service; the picture adds nothing');
  assert.ok(nodes(calSection(tree)).some(n => n.props.className === 'muse-cal-tile' && text(n) === 'S'), 'a missing file is the letter tile');
  assert.ok(nodes(calSection(tree)).some(n => n.props.className === 'muse-cal-tile logo' && n.props.style['--c'] === '#E50914'), 'a bundled logo still comes first');
  img.props.onError();
  tree = await page.settle();
  assert.ok(nodes(calSection(tree)).some(n => n.props.className === 'muse-cal-tile' && text(n) === 'H'), 'an image that fails to load falls back to the letter tile');
  page.unmount();
});

const SPEND = {days: 30, monthly_equivalent: [{currency: 'EUR', minor: 2998, text: 'EUR 29.98'}, {currency: 'USD', minor: 500, text: 'USD 5.00'}],
  next: {items: [
    {id: 's1@2026-12-28', ref: 's1', name: 'Netflix', date: '2026-12-28', price: 'EUR 17.99', logo: 'netflix'},
    {id: 's9@2026-12-29', ref: 's9', name: 'Hulu', date: '2026-12-29', price: 'EUR 9.99', logo: null, logo_file: 'c4fc05d048d93c01.png'}],
    totals: [{currency: 'EUR', minor: 2798, text: 'EUR 27.98'}, {currency: 'USD', minor: 0, text: 'USD 0.00'}]},
  price_changes: [{ref: 's1', name: 'Netflix', tracked: 'EUR 17.99', email: 'EUR 19.99'}]};
test('Calendar: the spend card shows the monthly equivalent in the saved currency, the next 30 days with their sum and logos, and price changes waiting for a tap', async () => {
  const base = calApi();
  const request = async (path, scope, options) => path === '/spend' ? SPEND : path.startsWith('/logos/') ? {type: 'image/png', data: 'AAAA'} : base.request(path, scope, options);
  const page = mount(request, null);
  let tree = await goTo(page, 'Calendar');
  tree = await page.settle();
  const card = nodes(tree).find(n => n.tag === 'section' && n.props['aria-labelledby'] === 'muse-cal-spend-h');
  assert.ok(card, 'the card is there');
  assert.match(text(card), /Subscription spend/);
  assert.match(text(card), /€29\.98 \+ \$5\.00 a month/, 'the first currency is the profile\'s, others follow; nothing is hardcoded');
  assert.match(text(card), /Next 30 days/);
  assert.match(text(card), /€27\.98/, 'the sum of the next 30 days');
  const rows = nodes(card).filter(n => n.props.className === 'muse-cal-spend-row');
  assert.deepEqual(rows.map(r => text(nodes(r).find(n => n.props.className === 'muse-cal-t'))), ['Netflix', 'Hulu']);
  assert.ok(nodes(card).some(n => n.props.className === 'muse-cal-tile logo'), 'a bundled logo');
  assert.ok(nodes(card).some(n => n.props.className === 'muse-cal-tile pic'), 'a fetched icon');
  assert.match(text(card), /Price changes/);
  assert.match(text(card), /The email says €19\.99; you track €17\.99/);
  assert.ok(!nodes(card).some(n => n.tag === 'button'), 'the card only reads: answering is on the notice');
  page.unmount();
});

test('Calendar: no spend card when the server has nothing to show or does not know /spend', async () => {
  const base = calApi();
  for (const answer of [() => { throw new Error('404'); }, () => ({days: 30, monthly_equivalent: [{currency: 'USD', minor: 0, text: 'USD 0.00'}], next: {items: [], totals: []}, price_changes: []})]) {
    const request = async (path, scope, options) => path === '/spend' ? answer() : base.request(path, scope, options);
    const page = mount(request, null);
    await goTo(page, 'Calendar');
    const tree = await page.settle();
    assert.ok(!nodes(tree).some(n => n.props['aria-labelledby'] === 'muse-cal-spend-h'));
    assert.ok(calSection(tree), 'the calendar still renders');
    page.unmount();
  }
});

test('Calendar: filters keep email renewals under Reminders and Money for subscriptions; sort by amount and name', async () => {
  const {request} = calApi();
  const page = mount(request, null);
  let tree = await goTo(page, 'Calendar');
  const show = calShow(tree);
  assert.deepEqual(nodes(show).filter(n => n.props.role === 'radio').map(text), ['All', 'Money', 'Reminders', 'Goals']);
  await click(show, 'Money'); tree = await page.settle();
  assert.deepEqual(calUpcoming(tree), ['Netflix']);
  assert.equal(cellFor(tree, 'Monday, December 28').props['aria-label'], 'Monday, December 28: Netflix, $17.99', 'the renewal is not money');
  await click(calShow(tree), 'Reminders'); tree = await page.settle();
  assert.deepEqual(calUpcoming(tree), ['Call the bank', 'Google One', 'Sam birthday']);
  await click(calShow(tree), 'Goals'); tree = await page.settle();
  assert.deepEqual(calUpcoming(tree), ['Ship the report']);
  assert.ok(!cellFor(tree, 'Monday, December 28'), 'no goal that day: a plain day');
  // Arrow keys move the chips.
  nodes(tree).find(n => n.props['aria-label'] === 'Show').props.onKeyDown({key: 'Home', preventDefault() {}}); tree = await page.settle();
  assert.equal(calUpcoming(tree).length, 5);
  await click(tree, 'By date'); tree = await page.settle();
  assert.deepEqual(nodes(tree).filter(n => n.props.role === 'menuitemradio').map(text), ['By date', 'By amount', 'By name']);
  await click(tree, 'By amount'); tree = await page.settle();
  assert.deepEqual(calUpcoming(tree), ['Netflix', 'Ship the report', 'Call the bank', 'Google One', 'Sam birthday']);
  assert.ok(!nodes(tree).some(n => n.props.role === 'menu'), 'picking closes the menu');
  await click(tree, 'By amount'); tree = await page.settle();
  nodes(tree).find(n => n.props.className === 'muse-cal-up-head').props.onKeyDown({key: 'Escape', preventDefault() {}}); tree = await page.settle();
  assert.ok(!nodes(tree).some(n => n.props.role === 'menu'), 'Esc closes the menu');
  await click(tree, 'By amount'); tree = await page.settle();
  await click(tree, 'By name'); tree = await page.settle();
  assert.deepEqual(calUpcoming(tree), ['Call the bank', 'Google One', 'Netflix', 'Sam birthday', 'Ship the report']);
  page.unmount();
});

test('Calendar: month chevrons load the next month (instantly without motion); the day sheet lists a busy day', async () => {
  const {request, calls} = calApi({calendar: path => path.endsWith('2027-01') ? CAL_JAN : CAL});
  const page = mount(request, null);
  let tree = await goTo(page, 'Calendar');
  await click(tree, 'Next month'); tree = await page.settle();
  assert.ok(calls.gets.includes('/calendar?month=2027-01'));
  assert.equal(text(nodes(calSection(tree)).find(n => n.tag === 'h2')), 'January 2027');
  assert.equal(text(nodes(tree).find(n => n.props.className === 'muse-cal-amount')), '$29.98');
  assert.equal(text(nodes(tree).find(n => n.props.className === 'muse-cal-label')), 'Due in January');
  assert.match(text(calSection(tree)), /Nothing coming up/);
  await click(tree, 'Previous month'); tree = await page.settle();
  assert.equal(calls.gets.at(-1), '/calendar?month=2026-12');
  await click(tree, 'Monday, December 28: Netflix, $17.99, and 1 more'); tree = await page.settle();
  const dlg = calDialog(tree);
  assert.equal(text(nodes(dlg).find(n => n.tag === 'h2')), 'Monday, Dec 28');
  assert.deepEqual(nodes(dlg).filter(n => n.props.className === 'muse-cal-t').map(text), ['Netflix', 'Google One']);
  await click(dlg, 'Close'); tree = await page.settle();
  assert.equal(calDialog(tree).children.filter(Boolean).length, 0, 'closing empties the dialog');
  page.unmount();
});

test('Calendar: reduced motion and no DOM change months instantly', () => {
  const saved = globalThis.window;
  try {
    delete globalThis.window;
    assert.equal(museReduced(), true, 'no window: nothing to animate');
    globalThis.window = {matchMedia: q => ({matches: q === '(prefers-reduced-motion: reduce)'})};
    assert.equal(museReduced(), true);
    globalThis.window = {matchMedia: () => ({matches: false})};
    assert.equal(museReduced(), false);
  } finally {
    if (saved === undefined) delete globalThis.window; else globalThis.window = saved;
  }
  assert.equal(museMoney('USD 1,234.50'), '$1,234.50');
  assert.equal(museMoney('AED 40.00'), 'AED 40.00', 'a code with no symbol stays a code');
  assert.deepEqual(museCalWeeks('2027-02').map(w => w.length), [7, 7, 7, 7], 'February 2027 starts on a Monday');
});

test('Calendar: reminder, renewal and date actions post /followups/{ref} with their verb, then Undo', async () => {
  const until = Date.now() / 1000 + 600;
  const {request, calls} = calApi({onPost: (path, body) => ({result: 'applied', ref: path.split('/')[2], verb: body.verb, undo_until: until, until: 1798300000})});
  const page = mount(request, null);
  let tree = await goTo(page, 'Calendar');
  await calOpenRow(tree, 'Call the bank'); tree = await page.settle();
  let dlg = calDialog(tree);
  assert.equal(text(nodes(dlg).find(n => n.tag === 'h2')), 'Reminder');
  assert.deepEqual(buttons(nodes(dlg).find(n => n.props.className === 'muse-cal-actions')).map(text), ['Drop', 'Snooze until tomorrow', 'Done']);
  await click(dlg, 'Done'); tree = await page.settle();
  assert.deepEqual(calls.posts.at(-1), {path: '/followups/c1', body: {verb: 'done'}, method: 'POST'});
  assert.equal(calls.gets.filter(p => p.startsWith('/calendar')).length, 2, 'the month reloads after a write');
  assert.match(text(calDialog(tree)), /Done\./);
  await click(calDialog(tree), 'Undo: Call the bank'); tree = await page.settle();
  assert.deepEqual(calls.posts.at(-1).body, {verb: 'undo'});
  assert.equal(calDialog(tree).children.filter(Boolean).length, 0, 'Undo closes the sheet');
  // A renewal found in email: Drop, Done, Track; the amount is never stored.
  await calOpenRow(tree, 'Google One'); tree = await page.settle();
  dlg = calDialog(tree);
  assert.match(text(dlg), /Not stored \(Muse never keeps amounts from email\)/);
  await click(dlg, 'Drop'); tree = await page.settle();
  assert.deepEqual(calls.posts.at(-1), {path: '/followups/r1', body: {verb: 'drop'}, method: 'POST'});
  assert.match(text(calDialog(tree)), /Dropped\./);
  await click(calDialog(tree), 'Close'); tree = await page.settle();
  // A date: Remove asks first.
  await calOpenRow(tree, 'Sam birthday'); tree = await page.settle();
  await click(calDialog(tree), 'Remove'); tree = await page.settle();
  assert.match(text(calDialog(tree)), /Remove this date\? Muse stops reminding you about it\./);
  const posts = calls.posts.length;
  await click(calDialog(tree), 'Keep date'); tree = await page.settle();
  assert.equal(calls.posts.length, posts, 'Keep date writes nothing');
  await click(calDialog(tree), 'Remove'); tree = await page.settle();
  await click(nodes(calDialog(tree)).find(n => n.props.className === 'muse-confirm'), 'Remove'); tree = await page.settle();
  assert.deepEqual(calls.posts.at(-1), {path: '/followups/d1', body: {verb: 'drop'}, method: 'POST'});
  assert.match(text(calDialog(tree)), /Removed\./);
  page.unmount();
});

test('Calendar: Track as subscription opens Add with the name and date only and creates through POST /subscriptions', async () => {
  const {request, calls} = calApi({onPost: () => ({result: 'created', id: 's9'})});
  const page = mount(request, null);
  let tree = await goTo(page, 'Calendar');
  await calOpenRow(tree, 'Google One'); tree = await page.settle();
  await click(calDialog(tree), 'Track as subscription'); tree = await page.settle();
  const dlg = calDialog(tree);
  assert.equal(text(nodes(dlg).find(n => n.tag === 'h2')), 'Track as subscription');
  assert.match(text(dlg), /Found in email: only the name and date are filled in/);
  assert.equal(inputById(tree, 'muse-sub-name').props.value, 'Google One');
  assert.equal(inputById(tree, 'muse-sub-next').props.value, '2026-12-28');
  assert.equal(inputById(tree, 'muse-sub-amount').props.value, '', 'never an amount from email');
  changeInput(inputById(tree, 'muse-sub-amount'), '2.99'); tree = await page.settle();
  await nodes(calDialog(tree)).find(n => n.tag === 'form').props.onSubmit({preventDefault() {}}); tree = await page.settle();
  assert.deepEqual(calls.posts.at(-1), {path: '/subscriptions', method: 'POST',
    body: {name: 'Google One', amount: '2.99', currency: 'USD', interval_count: 1, interval_unit: 'month', next_date: '2026-12-28', heads_up_days: 7}});
  assert.equal(text(nodes(calDialog(tree)).find(n => n.tag === 'h2')), 'Renewal found in email', 'saving goes back to the sheet it came from');
  page.unmount();
});

test('Follow-ups: a subscription found in mail offers Track as subscription and No, and Track opens the Calendar form with the mail price to confirm', async () => {
  const track = {name: 'Netflix', interval_count: 1, interval_unit: 'month', next_date: '2027-01-18', amount: '17.99', currency: 'USD'};
  const {request, calls} = calApi({onPost: () => ({result: 'created', id: 's9'}),
    follow: [{ref: 'suggestion:s1', kind: 'suggestion', title: 'Netflix', when: null, state: 'pending', verbs: ['drop'], track}]});
  const page = mount(request, null);
  let tree = await goTo(page, 'Follow-ups');
  const row = rowsIn(tree, 'Follow-ups')[0];
  assert.deepEqual(buttons(row).map(text), ['Track as subscription', 'No'], 'Yes (Done) is not offered for a mail suggestion: Track is the yes');
  await click(row, 'Track as subscription'); tree = await page.settle();
  const dlg = calDialog(tree);
  assert.equal(text(nodes(dlg).find(n => n.tag === 'h2')), 'Track as subscription');
  assert.match(text(dlg), /Found in email: check the name, cycle and date and the price, which is only what the mail showed, then save\./);
  assert.equal(inputById(tree, 'muse-sub-name').props.value, 'Netflix');
  assert.equal(inputById(tree, 'muse-sub-amount').props.value, '17.99', 'the mail price is prefilled and editable');
  assert.equal(inputById(tree, 'muse-sub-next').props.value, '2027-01-18');
  changeInput(inputById(tree, 'muse-sub-amount'), '15.00'); tree = await page.settle();
  await nodes(calDialog(tree)).find(n => n.tag === 'form').props.onSubmit({preventDefault() {}}); tree = await page.settle();
  assert.deepEqual(calls.posts.at(-1), {path: '/subscriptions', method: 'POST',
    body: {name: 'Netflix', amount: '15.00', currency: 'USD', interval_count: 1, interval_unit: 'month', next_date: '2027-01-18', heads_up_days: 7}});
  page.unmount();
});

test('Follow-ups: a mail suggestion without a price opens the form with an empty amount', async () => {
  const {request} = calApi({follow: [{ref: 'suggestion:s2', kind: 'suggestion', title: 'Hulu', when: null, state: 'pending', verbs: ['drop'],
    track: {name: 'Hulu', interval_count: 1, interval_unit: 'month', next_date: '2027-01-18', amount: '', currency: ''}}]});
  const page = mount(request, null);
  let tree = await goTo(page, 'Follow-ups');
  await click(rowsIn(tree, 'Follow-ups')[0], 'Track as subscription'); tree = await page.settle();
  assert.match(text(calDialog(tree)), /Found in email: check the name, cycle and date, and type the amount, then save\./);
  assert.equal(inputById(tree, 'muse-sub-amount').props.value, '');
  assert.equal(inputById(tree, 'muse-sub-name').props.value, 'Hulu');
  page.unmount();
});

test('Calendar: a goal deadline opens the goal, marks it done with evidence, or cancels after a confirm (Undo reopens)', async () => {
  // The goal routes answer done/cancelled with a 10-minute undo_until, reopened, or unchanged.
  const {request, calls} = calApi({onPost: path => path.endsWith('/reopen') ? {result: 'reopened', id: 'ship-report'}
    : {result: path.endsWith('/done') ? 'done' : 'cancelled', id: 'ship-report', undo_until: Date.now() / 1000 + 600}});
  const page = mount(request, null);
  let tree = await goTo(page, 'Calendar');
  await calOpenRow(tree, 'Ship the report'); tree = await page.settle();
  let dlg = calDialog(tree);
  assert.match(text(dlg), /Overdue/);
  await click(dlg, 'Open goal'); tree = await page.settle();
  assert.ok(calls.gets.some(p => p.startsWith('/goals/ship-report?')), 'Open goal opens it in the Goals sub-tab');
  await click(tree, '← Back to list');
  tree = await goTo(page, 'Calendar');
  await calOpenRow(tree, 'Ship the report'); tree = await page.settle();
  dlg = calDialog(tree);
  await click(dlg, 'Mark done'); tree = await page.settle();
  assert.equal(buttonIn(calDialog(tree), 'Mark done').props.disabled, true, 'evidence first');
  changeInput(inputById(tree, 'muse-cal-evidence'), 'https://example.com/report'); tree = await page.settle();
  await click(nodes(calDialog(tree)).find(n => n.props.className === 'muse-confirm'), 'Mark done'); tree = await page.settle();
  assert.deepEqual(calls.posts.at(-1), {path: '/goals/ship-report/done', body: {evidence: 'https://example.com/report'}, method: 'POST'});
  assert.match(text(calDialog(tree)), /Goal marked done\./);
  await click(calDialog(tree), 'Undo: Ship the report'); tree = await page.settle();
  assert.deepEqual(calls.posts.at(-1), {path: '/goals/ship-report/reopen', body: undefined, method: 'POST'});
  page.unmount();
  const second = calApi({onPost: () => ({result: 'cancelled', id: 'ship-report', undo_until: Date.now() / 1000 + 600})}), page2 = mount(second.request, null);
  tree = await goTo(page2, 'Calendar');
  await calOpenRow(tree, 'Ship the report'); tree = await page2.settle();
  await click(calDialog(tree), 'Cancel goal'); tree = await page2.settle();
  assert.match(text(calDialog(tree)), /Cancel this goal\?/);
  await click(nodes(calDialog(tree)).find(n => n.props.className === 'muse-confirm'), 'Cancel goal'); tree = await page2.settle();
  assert.deepEqual(second.calls.posts.at(-1), {path: '/goals/ship-report/cancel', body: undefined, method: 'POST'});
  page2.unmount();
  // Already closed elsewhere: the server says unchanged and the sheet says so, with no Undo.
  const third = calApi({onPost: () => ({result: 'unchanged', id: 'ship-report'})}), page3 = mount(third.request, null);
  tree = await goTo(page3, 'Calendar');
  await calOpenRow(tree, 'Ship the report'); tree = await page3.settle();
  await click(calDialog(tree), 'Cancel goal'); tree = await page3.settle();
  await click(nodes(calDialog(tree)).find(n => n.props.className === 'muse-confirm'), 'Cancel goal'); tree = await page3.settle();
  assert.match(text(calDialog(tree)), /No change\./);
  assert.ok(!buttonIn(calDialog(tree), 'Undo: Ship the report'));
  page3.unmount();
});

test('Calendar Manage: the renewals switch, stats, 12 bars, create, update only changed fields, pause with Undo, and Forget after a confirm', async () => {
  const puts = [];
  const settings = settingsData({brief: false, subscriptions: true}, {capabilities: {writes: ['preferences']}});
  const {request: base, calls} = calApi({settings, onPost: (path, body) => path.endsWith('/state') ? {result: 'changed', id: 's1', state: body.state} : {result: 'ok', id: 's1'}});
  const request = async (path, scope, options) => {
    if (path === '/preferences') { puts.push(options.body); return {preferences: savedPrefs(settings.preferences, options.body, 'r2'), next_brief: null}; }
    return base(path, scope, options);
  };
  const page = mount(request, null);
  let tree = await goTo(page, 'Calendar');
  await click(tree, 'Manage subscriptions'); tree = await page.settle();
  let dlg = calDialog(tree);
  assert.ok(calls.gets.includes('/subscriptions'));
  assert.equal(dlg.props.className, 'muse-cal-dlg wide');
  assert.equal(text(nodes(dlg).find(n => n.tag === 'h2')), 'Subscriptions');
  const sw = nodes(dlg).find(n => n.props.role === 'switch');
  assert.equal(sw.props.checked, true);
  sw.props.onChange({target: {checked: false}}); tree = await page.settle();
  assert.deepEqual(puts.at(-1), {expected_revision: 'r1', subscriptions: false});
  dlg = calDialog(tree);
  assert.deepEqual(nodes(dlg).filter(n => n.props.className === 'muse-cal-stat').map(n => text(n)), ['$29.98Monthly equivalent', 'Netflix · $17.99Next renewal · Monday, Dec 28', '1Active']);
  assert.equal(nodes(nodes(dlg).find(n => n.props.className === 'muse-cal-bars')).filter(n => n.tag === 'span').length, 12);
  assert.match(nodes(dlg).find(n => n.props.className === 'muse-cal-chart').props['aria-label'], /^Next 12 months in USD, December to November/);
  assert.match(text(dlg), /Netflix\$17\.99 \/ month · renews Dec 28/);
  assert.match(text(dlg), /Zine club\$4\.00 every 3 months · not renewing/);
  // Search and status.
  changeInput(nodes(dlg).find(n => n.props['aria-label'] === 'Search subscriptions'), 'zine'); tree = await page.settle();
  assert.deepEqual(nodes(calDialog(tree)).filter(n => n.tag === 'li').map(n => text(nodes(n).find(x => x.props.className === 'muse-cal-t'))), ['Zine club']);
  changeInput(nodes(calDialog(tree)).find(n => n.props['aria-label'] === 'Search subscriptions'), ''); tree = await page.settle();
  await click(nodes(calDialog(tree)).find(n => n.props['aria-label'] === 'Status'), 'Paused'); tree = await page.settle();
  assert.equal(nodes(calDialog(tree)).filter(n => n.tag === 'li').length, 1);
  await click(nodes(calDialog(tree)).find(n => n.props['aria-label'] === 'Status'), 'All'); tree = await page.settle();
  // Pause, then Undo sets it active again.
  await click(calDialog(tree), 'Pause Netflix'); tree = await page.settle();
  assert.deepEqual(calls.posts.at(-1), {path: '/subscriptions/s1/state', body: {state: 'paused'}, method: 'POST'});
  assert.match(text(calDialog(tree)), /Paused\./);
  await click(calDialog(tree), 'Undo Netflix'); tree = await page.settle();
  assert.deepEqual(calls.posts.at(-1), {path: '/subscriptions/s1/state', body: {state: 'active'}, method: 'POST'});
  await click(calDialog(tree), 'Reactivate Zine club'); tree = await page.settle();
  assert.deepEqual(calls.posts.at(-1).body, {state: 'active'});
  // Edit sends only what changed.
  await click(calDialog(tree), 'Edit Netflix'); tree = await page.settle();
  assert.equal(text(nodes(calDialog(tree)).find(n => n.tag === 'h2')), 'Edit subscription');
  assert.equal(inputById(tree, 'muse-sub-amount').props.value, '17.99');
  changeInput(inputById(tree, 'muse-sub-amount'), '19.99'); tree = await page.settle();
  nodes(calDialog(tree)).find(n => n.tag === 'input' && n.props.type === 'radio' && n.props['aria-label'] === 'teal').props.onChange(); tree = await page.settle();
  await nodes(calDialog(tree)).find(n => n.tag === 'form').props.onSubmit({preventDefault() {}}); tree = await page.settle();
  assert.deepEqual(calls.posts.at(-1), {path: '/subscriptions/s1/update', body: {amount: '19.99', color: '#0e8e80'}, method: 'POST'});
  assert.equal(text(nodes(calDialog(tree)).find(n => n.tag === 'h2')), 'Subscriptions', 'Save goes back to Manage');
  // Add: a quick pick fills the name and category.
  await click(calDialog(tree), 'Add subscription'); tree = await page.settle();
  await click(nodes(calDialog(tree)).find(n => n.props.className === 'muse-cal-picks'), 'Spotify'); tree = await page.settle();
  assert.equal(inputById(tree, 'muse-sub-name').props.value, 'Spotify');
  assert.equal(inputById(tree, 'muse-sub-category').props.value, 'Music');
  changeInput(inputById(tree, 'muse-sub-amount'), '11.99');
  changeInput(inputById(tree, 'muse-sub-next'), '2027-01-03'); tree = await page.settle();
  await nodes(calDialog(tree)).find(n => n.tag === 'form').props.onSubmit({preventDefault() {}}); tree = await page.settle();
  assert.deepEqual(calls.posts.at(-1), {path: '/subscriptions', method: 'POST',
    body: {name: 'Spotify', amount: '11.99', currency: 'USD', interval_count: 1, interval_unit: 'month', next_date: '2027-01-03', heads_up_days: 7, category: 'Music'}});
  // Forget asks first and has no Undo.
  await click(calDialog(tree), 'Forget Netflix'); tree = await page.settle();
  assert.match(text(calDialog(tree)), /Forget this subscription\? Muse deletes it and its reminders\. This cannot be undone\./);
  const before = calls.posts.length;
  await click(calDialog(tree), 'Keep it'); tree = await page.settle();
  assert.equal(calls.posts.length, before);
  await click(calDialog(tree), 'Forget Netflix'); tree = await page.settle();
  await click(nodes(calDialog(tree)).find(n => n.props.className === 'muse-confirm'), 'Forget'); tree = await page.settle();
  assert.deepEqual(calls.posts.at(-1), {path: '/subscriptions/s1/forget', body: undefined, method: 'POST'});
  assert.ok(!buttonIn(calDialog(tree), 'Undo Netflix'), 'no Undo after Forget');
  page.unmount();
});

test('Calendar Manage: a write error shows the server message and keeps the form', async () => {
  const {request} = calApi({onPost: () => { const e = new Error('amount must be a decimal like 9.99'); e.status = 400; throw e; }});
  const page = mount(request, null);
  let tree = await goTo(page, 'Calendar');
  await click(tree, 'Manage subscriptions'); tree = await page.settle();
  await click(calDialog(tree), 'Add subscription'); tree = await page.settle();
  changeInput(inputById(tree, 'muse-sub-name'), 'Gym'); changeInput(inputById(tree, 'muse-sub-amount'), 'ten'); changeInput(inputById(tree, 'muse-sub-next'), '2027-01-03');
  tree = await page.settle();
  await nodes(calDialog(tree)).find(n => n.tag === 'form').props.onSubmit({preventDefault() {}}); tree = await page.settle();
  assert.match(text(alerts(calDialog(tree))[0]), /amount must be a decimal like 9\.99/);
  assert.equal(inputById(tree, 'muse-sub-amount').props.value, 'ten');
  page.unmount();
});

test('Calendar Manage: CSV import previews first and imports only on confirm; Export goes through the host download', async () => {
  const preview = {confirmed: false, rows: [{line: 2, status: 'ok', name: 'Hulu'}, {line: 3, status: 'existing', name: 'Netflix'}, {line: 4, status: 'error', field: 'amount', error: 'amount must be a decimal'}],
    counts: {ok: 1, existing: 1, error: 1}};
  const {request, calls} = calApi({onPost: (path, body) => ({...preview, confirmed: body.confirm})});
  const downloads = [];
  const scope = {key: 'host:p', profile: 'p', connection: 'local', label: 'Local · p', current: () => true};
  const page = mount(request, null, scope);
  let tree = await goTo(page, 'Calendar');
  await click(tree, 'Manage subscriptions'); tree = await page.settle();
  assert.match(text(calDialog(tree)), /Export CSV is on the Hermes Dashboard\./, 'no download door (Desktop): a note instead');
  await click(calDialog(tree), 'Import CSV'); tree = await page.settle();
  const file = {text: async () => 'name,amount\nHulu,7.99'};
  inputById(tree, 'muse-cal-csv').props.onChange({target: {files: [file]}});
  await flush(); tree = await page.settle();
  assert.deepEqual(calls.posts.at(-1), {path: '/subscriptions/import', body: {csv: 'name,amount\nHulu,7.99', confirm: false}, method: 'POST'});
  const dlg = calDialog(tree);
  assert.match(text(dlg), /Preview: 1 will be added, 1 already tracked, 1 with errors\./);
  assert.match(text(dlg), /Line 4: \(no name\) · not imported \(amount: amount must be a decimal\)/);
  await click(dlg, 'Import 1'); tree = await page.settle();
  assert.deepEqual(calls.posts.at(-1).body, {csv: 'name,amount\nHulu,7.99', confirm: true});
  assert.match(text(calDialog(tree)), /Imported: 1 added/);
  page.unmount();
  // With the Dashboard's download door, Export calls it with the CSV route.
  const dash = calApi();
  const page2 = mountWithDownload(dash.request, (path, s, name) => { downloads.push([path, s.profile, name]); return Promise.resolve(); });
  tree = await goTo(page2, 'Calendar');
  await click(tree, 'Manage subscriptions'); tree = await page2.settle();
  await click(calDialog(tree), 'Export CSV'); tree = await page2.settle();
  assert.deepEqual(downloads, [['/subscriptions/export.csv', 'p', 'subscriptions.csv']]);
  page2.unmount();
});

// 1.0.7: Planner opens on the Calendar, so a badly shaped month must show the card's error, never break the page.
test('Calendar: a malformed /calendar answer shows the load error with Retry, and the other sub-tabs still work', async () => {
  for (const bad of [{...CAL, items: null}, (({totals, ...rest}) => rest)(CAL), null, {items: []}]) {
    const {request} = calApi({calendar: () => bad});
    const page = mount(request, null);
    let tree = await page.settle();
    await click(tree, 'Planner');
    tree = await page.settle();
    assert.match(text(alerts(calSection(tree))[0]), /Could not load the calendar\./);
    assert.ok(buttonIn(calSection(tree), 'Retry'));
    tree = await goTo(page, 'Goals');
    assert.ok(nodes(tree).some(n => n.props.id === 'muse-panel-goals'), 'Goals still opens');
    tree = await goTo(page, 'Follow-ups');
    assert.ok(nodes(tree).some(n => n.props.id === 'muse-panel-followups'), 'Follow-ups still opens');
    page.unmount();
  }
});

test('Calendar: empty state, loading and a load error with Retry', async () => {
  const empty = {...CAL, totals: [{currency: 'USD', minor: 0, text: 'USD 0.00'}], items: [], upcoming: [], empty: true};
  let fail = true;
  const {request, calls} = calApi({calendar: () => { if (fail) throw new Error('HTTP 503'); return empty; }});
  const page = mount(request, null);
  let tree = await goTo(page, 'Calendar');
  assert.match(text(alerts(calSection(tree))[0]), /Could not load the calendar\./);
  fail = false;
  await click(calSection(tree), 'Retry'); tree = await page.settle();
  const cal = calSection(tree);
  assert.equal(text(nodes(cal).find(n => n.props.className === 'muse-cal-amount')), '$0.00');
  assert.match(text(cal), /Add a subscription to see what is left to pay each month\./);
  assert.match(text(cal), /Nothing here yet/);
  assert.match(text(cal), /Subscriptions, reminders, goal deadlines and birthdays appear here\./);
  await click(cal, 'Add subscription'); tree = await page.settle();
  assert.equal(text(nodes(calDialog(tree)).find(n => n.tag === 'h2')), 'Add subscription');
  assert.equal(calls.gets.filter(p => p.startsWith('/calendar')).length, 2);
  page.unmount();
});

test('Calendar: once a snooze\'s Undo window ends the sheet shows the item\'s actions again', async () => {
  const {request} = calApi({onPost: (path, body) => ({result: 'applied', ref: 'c1', verb: body.verb, undo_until: Date.now() / 1000 + 0.05, until: 1798300000})});
  const page = mount(request, null);
  let tree = await goTo(page, 'Calendar');
  await calOpenRow(tree, 'Call the bank'); tree = await page.settle();
  await click(calDialog(tree), 'Snooze until tomorrow'); tree = await page.settle();
  assert.ok(buttonIn(calDialog(tree), 'Undo: Call the bank'));
  await new Promise(resolve => setTimeout(resolve, 400)); tree = await page.settle();
  const acts = () => buttons(nodes(calDialog(tree)).find(n => n.props.className === 'muse-cal-actions')).map(text);
  assert.deepEqual(acts(), ['Drop', 'Snooze until tomorrow', 'Done'], 'the open sheet gets its actions back');
  await click(calDialog(tree), 'Close'); tree = await page.settle();
  await calOpenRow(tree, 'Call the bank'); tree = await page.settle();
  assert.deepEqual(acts(), ['Drop', 'Snooze until tomorrow', 'Done'], 'and so does a reopened one');
  page.unmount();
});

test('Calendar: a result with no Undo (unchanged) shows once; reopening the item shows its actions', async () => {
  const {request} = calApi({onPost: () => ({result: 'unchanged', ref: 'c1', verb: 'done'})});
  const page = mount(request, null);
  let tree = await goTo(page, 'Calendar');
  await calOpenRow(tree, 'Call the bank'); tree = await page.settle();
  await click(calDialog(tree), 'Done'); tree = await page.settle();
  assert.match(text(calDialog(tree)), /No change\./);
  await click(calDialog(tree), 'Close'); tree = await page.settle();
  await calOpenRow(tree, 'Call the bank'); tree = await page.settle();
  assert.ok(buttonIn(calDialog(tree), 'Done'), 'the stale result is gone');
  page.unmount();
});

test('Calendar: a finger swipe changes the month, a mouse drag never does, and a cancelled pointer forgets the swipe', async () => {
  const {request, calls} = calApi({calendar: path => path.endsWith('2027-01') ? CAL_JAN : path.endsWith('2026-11') ? {...CAL, month: '2026-11', items: [], upcoming: []} : CAL});
  const page = mount(request, null);
  let tree = await goTo(page, 'Calendar');
  const wrap = () => nodes(tree).find(n => n.props.className === 'muse-cal-wrap');
  const swipe = (type, x1, x2, cancel) => { wrap().props.onPointerDown({pointerType: type, clientX: x1, clientY: 100}); if (cancel) wrap().props.onPointerCancel(); wrap().props.onPointerUp({pointerType: type, clientX: x2, clientY: 104}); };
  swipe('mouse', 300, 100); tree = await page.settle();
  assert.ok(!calls.gets.some(p => p.includes('month=')), 'a mouse drag selects text, it does not turn the page');
  swipe('touch', 300, 100, true); tree = await page.settle();
  assert.ok(!calls.gets.some(p => p.includes('month=')), 'pointercancel (the page scrolled) is not a swipe');
  swipe('touch', 300, 100); await flush(); tree = await page.settle();
  assert.equal(calls.gets.at(-1), '/calendar?month=2027-01', 'swipe left: next month');
  swipe('touch', 100, 300); await flush(); tree = await page.settle();
  assert.equal(calls.gets.at(-1), '/calendar?month=2026-12', 'swipe right: previous month');
  assert.ok(source.includes('@media (pointer:coarse){.muse-cal-wrap{user-select:none}}') && !source.includes('touch-action:pan-y;user-select:none'), 'mouse text stays selectable');
  page.unmount();
});

test('Calendar: the sheet closes on a backdrop click only when the press began on the backdrop', async () => {
  const {request} = calApi();
  const page = mount(request, null);
  let tree = await goTo(page, 'Calendar');
  const listeners = {}, node = {open: true, closed: 0, addEventListener: (type, fn) => { listeners[type] = fn; }, close() { this.closed++; }};
  calDialog(tree).props.ref(node);
  const input = {};
  listeners.pointerdown({target: input}); listeners.click({target: node});
  assert.equal(node.closed, 0, 'a drag out of a field keeps the form');
  listeners.pointerdown({target: node}); listeners.click({target: node});
  assert.equal(node.closed, 1);
  listeners.pointerdown({target: node}); listeners.click({target: input});
  assert.equal(node.closed, 1, 'a click inside the sheet never closes it');
  page.unmount();
});

test('Calendar: a 404 or 409 on an action reloads the month and the subscriptions, so the dead action goes away', async () => {
  for (const status of [404, 409]) {
    const {request, calls} = calApi({onPost: () => { const e = new Error('gone'); e.status = status; throw e; }});
    const page = mount(request, null);
    let tree = await goTo(page, 'Calendar');
    await click(tree, 'Manage subscriptions'); tree = await page.settle();
    const before = {cal: calls.gets.filter(p => p.startsWith('/calendar')).length, subs: calls.gets.filter(p => p === '/subscriptions').length};
    await click(calDialog(tree), 'Pause Netflix'); tree = await page.settle();
    assert.equal(calls.gets.filter(p => p.startsWith('/calendar')).length, before.cal + 1, status + ' reloads the month');
    assert.equal(calls.gets.filter(p => p === '/subscriptions').length, before.subs + 1, status + ' reloads the subscriptions');
    assert.match(text(alerts(calDialog(tree))[0]), /gone/);
    page.unmount();
  }
});

test('Calendar: a reload after a write never cancels a month change in flight', async () => {
  const jan = deferred();
  const {request, calls} = calApi({calendar: path => path.endsWith('2027-01') ? jan.promise : CAL, onPost: (path, body) => ({result: 'applied', verb: body.verb, undo_until: Date.now() / 1000 + 600})});
  const page = mount(request, null);
  let tree = await goTo(page, 'Calendar');
  await calOpenRow(tree, 'Call the bank'); tree = await page.settle();
  click(tree, 'Next month'); tree = await page.settle();  // not awaited: January stays in flight
  await click(calDialog(tree), 'Done'); tree = await page.settle();
  assert.equal(calls.gets.filter(p => p === '/calendar?month=2026-12').length, 1, 'the write reloaded the month');
  jan.resolve(CAL_JAN); await flush(); page.rerender(); tree = await page.settle();
  assert.equal(text(nodes(calSection(tree)).find(n => n.tag === 'h2')), 'January 2027', 'the month change still lands');
  page.unmount();
});

test('Calendar: Today returns to the current month and shows only away from it', async () => {
  const {request, calls} = calApi({calendar: path => path.endsWith('2027-01') ? CAL_JAN : CAL});
  const page = mount(request, null);
  let tree = await goTo(page, 'Calendar');
  assert.ok(!buttonIn(calSection(tree), 'Go to this month'), 'no Today on the current month');
  await click(tree, 'Next month'); tree = await page.settle();
  assert.equal(text(buttonIn(calSection(tree), 'Go to this month')), 'Today');
  await click(calSection(tree), 'Go to this month'); tree = await page.settle();
  assert.equal(calls.gets.at(-1), '/calendar?month=2026-12');
  assert.equal(text(nodes(calSection(tree)).find(n => n.tag === 'h2')), 'December 2026');
  assert.ok(!buttonIn(calSection(tree), 'Go to this month'));
  page.unmount();
});

test('Calendar: colour swatches get a 44 px hit area on a phone', () => {
  assert.ok(source.includes('.muse-cal-sw{gap:14px}.muse-cal-sw label::before{content:"";position:absolute;inset:-7px}'), '30 px swatch + 7 px each side = 44 px, and the 14 px gap keeps neighbours apart');
  assert.ok(source.includes('.muse-cal-picks button{height:44px}'));
});

test('a goal shows the text of its progress notes, in the list and in its detail', async () => {
  const progress = [{at: 1, note: 'Outline agreed', by: 'user'}, {at: 2, note: 'Draft waits for review', by: 'user'}];
  const goal = {id: 'g1', title: 'Finish the post', status: 'active', created: 1, updated: 2, waiting_user: true};
  const list = api({goals: [{...goal, latest_progress: progress[1]}]});
  const page = mount(async path => path.startsWith('/goals/g1') ?
    {id: 'g1', kind: 'goal', body: '', metadata: {...goal, progress}, next_offset: null, complete: true} : list(path));
  let tree = await goTo(page, 'Goals');
  assert.match(text(tree), /Latest: Draft waits for review/);
  nodes(tree).find(n => n.props.className === 'muse-row').props.onClick();
  await new Promise(resolve => setTimeout(resolve, 5));
  tree = await page.settle();
  const shown = text(tree);
  assert.match(shown, /Outline agreed/);
  assert.match(shown, /Draft waits for review/);
  assert.doesNotMatch(shown, /undefined/);
  page.unmount();
});

test('warning and success colors resolve on a host without --color-warning and --color-success', () => {
  // Hermes Desktop defines neither; currentColor there made the badge text and its fill the same color.
  for (const token of ['--muse-warn', '--muse-ok']) {
    const value = source.match(new RegExp(token + ':([^;]+);'))[1];
    assert.match(value, /var\(--ui-[a-z-]+,#[0-9a-f]{6}\)/, token);
    assert.doesNotMatch(value, /currentColor/, token);
  }
});

// 1.0.42: Language and region (clock style, weekend days), saved right away.
test('Language and region: clock and work days save right away and at least one work day stays', async () => {
  const schemas = {...briefingSchemas, clock: {type: ['string', 'null'], enum: ['24h', '12h']}, work_days: {type: 'array', items: {type: 'integer', minimum: 0, maximum: 6}, minItems: 1, maxItems: 7}};
  const puts = [];
  let base = settingsFull({values: {...briefingValues, clock: null, work_days: [0, 1, 2, 3, 4]}, fields: schemas, writes: Object.keys(schemas)});
  const request = async (path, scope, opts) => {
    if (path === '/preferences') { puts.push(opts.body); base = {...base, preferences: savedPrefs(base.preferences, opts.body, 'r' + (puts.length + 1))}; return {preferences: base.preferences}; }
    if (path === '/settings') return base;
    return api()(path);
  };
  const {page, tree} = await manageWith(request);
  const card = manageCardByLabel(tree, 'Language and region');
  assert.ok(card, 'the group renders');
  const radios = buttons(card).filter(b => b.props.role === 'radio');
  assert.deepEqual(radios.map(text), ['Default', '12-hour', '24-hour']);
  radios[1].props.onClick();
  await page.settle();
  const days = buttons(manageCardByLabel(await page.settle(), 'Language and region')).filter(b => b.props['aria-label'] && b.props['aria-pressed'] !== undefined);
  assert.deepEqual(days.map(b => b.props['aria-pressed']), [true, true, true, true, true, false, false]);
  days[5].props.onClick();
  await page.settle();
  assert.deepEqual(puts, [{expected_revision: 'r1', clock: '12h'}, {expected_revision: 'r2', work_days: [0, 1, 2, 3, 4, 5]}]);
  page.unmount();
});
