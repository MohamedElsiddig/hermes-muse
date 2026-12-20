// Run: node --test tests/page_actions.test.mjs (no Hermes or React needed).
// The page's "in chat" buttons (#21) and the Runs/Findings views, rendered with a minimal hook runtime.
import {test} from 'node:test';
import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';

const read = path => readFileSync(new URL(path, import.meta.url), 'utf8');
const source = read('../ui/page.js');
const {makeMusePage, museDraftText, museComposerDraft} =
  new Function(source + '\nreturn {makeMusePage, museDraftText, museComposerDraft};')();

// Just enough React to render MusePage, run its effects and click its buttons.
function mount(request, draft, scope = {key: 'host:p', profile: 'p', connection: 'local', label: 'Local · p', current: () => true}, profileAdmin = null) {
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
  const Page = makeMusePage(React, () => scope, request, draft, profileAdmin);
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

test('Dashboard (no composer): every in-chat button shows the message to copy', async () => {
  const page = mount(api(), null);
  let tree = await page.settle();
  click(tree, 'Ideas');
  tree = await page.settle();
  for (const label of ['Discuss idea in chat', 'Accept idea in chat']) assert.ok(buttons(tree).some(b => text(b) === label));
  await click(tree, 'Accept idea in chat');
  tree = await page.settle();
  const box = panel(tree);
  assert.ok(box, 'a click always shows a result');
  assert.match(text(box), /Copy it and paste it/);
  assert.equal(nodes(box).find(n => n.tag === 'textarea').props.value,
    'I accept Muse idea idea-1 "Try a standing desk"; please take it on. Read its current state before changing anything.');
  assert.ok(buttons(box).some(b => text(b) === 'Copy message'));
  page.unmount();
});

test('Desktop: a draft the chat accepted is confirmed; a refused one falls back to copy with the reason', async () => {
  for (const [result, expect] of [[{ok: true}, /Added to your chat/], [{ok: false, reason: 'No chat of this profile is open next to this page.'}, /No chat of this profile.*Copy it/]]) {
    const sent = [];
    const page = mount(api(), async value => { sent.push(value); return result; });
    let tree = await page.settle();
    click(tree, 'Findings');
    tree = await page.settle();
    await click(tree, 'Dismiss in chat');
    tree = await page.settle();
    assert.match(text(panel(tree)), expect);
    assert.equal(sent.length, 1);
    assert.match(sent[0], /^Please dismiss Muse finding finding-1 /);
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
  let tree = await page.settle();
  click(tree, 'Goals');
  tree = await page.settle();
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
    ['Feed', 'Ideas', 'Goals', 'Runs', 'Findings', 'Manage']);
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

test('both hosts are built from this page: Dashboard passes no draft, Desktop drafts only through museComposerDraft', () => {
  const dist = read('../dashboard/dist/index.js'), desktop = read('../desktop/plugin.js');
  assert.ok(dist.includes(source) && desktop.includes(source), 'run python ui/build.py');
  assert.ok(dist.includes('makeMusePage(React,useScope,request,null,profileAdmin)'));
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
