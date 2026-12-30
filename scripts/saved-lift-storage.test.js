const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const test = require('node:test');
const ts = require('typescript');
const vm = require('node:vm');
const selectionPolicy = require('../lib/savedLiftSelectionPolicy');

const tick = () => new Promise(setImmediate);
const VIEW_KEY = 'peso.saved-lifts.view';
const JOB_KEY = 'peso.saved-lift-export-job:fixture-owner';
const OTHER_OWNER_KEY = 'peso.saved-lift-export-job:other-owner';
const queuedJob = { id: 'fixture-job', status: 'queued', lift_count: 1 };
const restoredJob = { id: 'restored-job', status: 'processing', lift_count: 1 };

// Run the real component and its local storage helpers, not a parallel copy of
// their logic. Synthetic React hooks let us exercise effects and button presses
// without starting a browser, calling the backend or touching real storage.
const filename = path.join(__dirname, '../src/web/web-app.tsx');
const source = ts.createSourceFile(filename, fs.readFileSync(filename, 'utf8'), ts.ScriptTarget.Latest, true, ts.ScriptKind.TSX);
const declarations = source.statements.filter(node => ts.isFunctionDeclaration(node) &&
  ['SavedLiftsScreen', 'readSavedLiftStorage', 'writeSavedLiftStorage'].includes(node.name?.text));
assert.equal(declarations.filter(node => node.name.text === 'SavedLiftsScreen').length, 1);
const compiled = ts.transpileModule(declarations.map(node => node.getText(source)).join('\n') + '\nSavedLiftsScreen;', {
  compilerOptions: { jsx: ts.JsxEmit.React, target: ts.ScriptTarget.ES2022 },
}).outputText;

function fixture({ denyAccessor = false, denyReads = false, denyWrites = false, denyJobRead = false, denyJobWrite = false, rejectExport = false, restoreJob = false } = {}) {
  const values = new Map([[VIEW_KEY, 'grid'], [OTHER_OWNER_KEY, 'unrelated-job']]);
  if (restoreJob) values.set(JOB_KEY, restoredJob.id);
  const reads = [], writes = [], submissions = [], polls = [], slots = [], effects = [], timers = [];
  const storage = {
    getItem(key) {
      reads.push(key);
      if (denyReads || (denyJobRead && key === JOB_KEY)) throw new DOMException('Blocked read', 'SecurityError');
      return values.get(key) ?? null;
    },
    setItem(key, value) {
      writes.push([key, value]);
      if (denyWrites || (denyJobWrite && key === JOB_KEY)) throw new DOMException('Full', 'QuotaExceededError');
      values.set(key, value);
    },
  };
  const window = {};
  Object.defineProperty(window, 'localStorage', { get() {
    if (denyAccessor) throw new DOMException('Blocked accessor', 'SecurityError');
    return storage;
  } });
  let cursor = 0;
  const changed = (a, b) => !a || a.length !== b.length || a.some((v, i) => !Object.is(v, b[i]));
  const lifts = [{ id: 'fixture-lift', exercise_type: 'squat' }];
  const context = {
    ...selectionPolicy,
    window,
    Error,
    process: { env: {} },
    useNavigate: () => () => {},
    useAuth: () => ({ session: { access_token: 'fixture-token' }, user: { id: 'fixture-owner' } }),
    useSavedLiftLibrary: () => ({ lifts, loading: false, error: null }),
    useState(initial) {
      const i = cursor++;
      if (!slots[i]) slots[i] = { value: typeof initial === 'function' ? initial() : initial };
      return [slots[i].value, value => {
        slots[i].value = typeof value === 'function' ? value(slots[i].value) : value;
      }];
    },
    useMemo: fn => fn(),
    useEffect(fn, deps) {
      const i = cursor++;
      if (!slots[i] || changed(slots[i].deps, deps)) {
        const previous = slots[i];
        slots[i] = { deps };
        effects.push(() => { previous?.cleanup?.(); slots[i].cleanup = fn(); });
      }
    },
    setTimeout(fn, delay) { const timer = { fn, delay, cleared: false }; timers.push(timer); return timer; },
    clearTimeout(timer) { if (timer) timer.cleared = true; },
    async createSavedLiftExport(ids, token) {
      submissions.push({ ids: Array.from(ids), token });
      if (rejectExport) throw new Error('Synthetic export rejected');
      return queuedJob;
    },
    async getSavedLiftExport(id, token) {
      polls.push({ id, token });
      return id === restoredJob.id ? restoredJob : queuedJob;
    },
    titleCase: value => value,
    handleCheckedControlKeyDown: () => {},
    styles: new Proxy({}, { get: () => ({}) }),
    React: { createElement: (type, props, ...children) => ({ type, props: props || {}, children }) },
    ...Object.fromEntries(['PageScroll', 'View', 'Text', 'ActionButton', 'WebPressable', 'LiftGridCard', 'LiftRow'].map(type => [type, type])),
  };
  const component = vm.runInNewContext(compiled, context);
  function render() {
    cursor = 0;
    const tree = component();
    for (const effect of effects.splice(0)) effect();
    return tree;
  }
  return { render, values, reads, writes, submissions, polls, timers,
    unmount: () => slots.forEach(slot => slot.cleanup?.()) };
}

function nodes(tree) {
  if (!tree || typeof tree !== 'object') return [];
  if (Array.isArray(tree)) return tree.flatMap(nodes);
  return [tree, ...nodes(tree.children)];
}
function button(tree, label) {
  const found = nodes(tree).find(node => node.type === 'ActionButton' && node.props.label === label);
  assert.ok(found, label);
  return found.props;
}
function textContent(tree) {
  if (Array.isArray(tree)) return tree.map(textContent).join('');
  return typeof tree === 'object' && tree !== null ? textContent(tree.children) : typeof tree === 'string' || typeof tree === 'number' ? String(tree) : '';
}
function selectLift(f, tree) {
  button(tree, 'Select lifts').onPress();
  tree = f.render();
  const card = nodes(tree).find(node => ['LiftGridCard', 'LiftRow'].includes(node.type));
  assert.ok(card);
  card.props.onPress();
  return f.render();
}

test('Saved Lifts loads and changes the existing view, restores only the current owner export pointer', async t => {
  const f = fixture({ restoreJob: true });
  t.after(f.unmount);
  let tree = f.render();
  assert.ok(nodes(tree).some(node => node.type === 'LiftGridCard'));
  await tick(); tree = f.render();
  await tick(); tree = f.render();
  assert.match(textContent(tree), /Preparing 1 Saved Lift/);
  assert.deepEqual(f.polls, [{ id: restoredJob.id, token: 'fixture-token' }]);
  assert.deepEqual(f.reads, [VIEW_KEY, JOB_KEY]);
  const list = nodes(tree).find(node => node.props?.accessibilityLabel === 'list View');
  assert.ok(list); list.props.onPress();
  tree = f.render();
  assert.ok(nodes(tree).some(node => node.type === 'LiftRow'));
  assert.equal(f.values.get(VIEW_KEY), 'list');
  assert.equal(f.values.get(OTHER_OWNER_KEY), 'unrelated-job');
});

for (const fault of ['denyAccessor', 'denyReads', 'denyWrites', 'denyJobRead', 'denyJobWrite']) {
  test(`Saved Lift export acknowledgement survives ${fault} without false failure or duplicate submission`, async t => {
    const f = fixture({ [fault]: true });
    t.after(f.unmount);
    let tree = f.render();
    assert.ok(nodes(tree).some(node => node.type === (['denyAccessor', 'denyReads'].includes(fault) ? 'LiftRow' : 'LiftGridCard')));
    tree = selectLift(f, tree);
    button(tree, 'Export ZIP').onPress();
    await tick(); tree = f.render();
    await tick(); tree = f.render();
    assert.deepEqual(f.submissions, [{ ids: ['fixture-lift'], token: 'fixture-token' }]);
    assert.deepEqual(f.polls, [{ id: queuedJob.id, token: 'fixture-token' }]);
    assert.ok(f.timers.some(timer => timer.delay === 2000 && !timer.cleared));
    assert.match(textContent(tree), /Preparing 1 Saved Lift/);
    assert.doesNotMatch(textContent(tree), /Unable to|Blocked|Full|Export ZIP|1 selected/);
    button(tree, 'Select lifts');
    assert.equal(f.values.get(OTHER_OWNER_KEY), 'unrelated-job');
    assert.ok(f.reads.every(key => [VIEW_KEY, JOB_KEY].includes(key)));
    assert.ok(f.writes.every(([key, value]) => key === VIEW_KEY || (key === JOB_KEY && value === queuedJob.id)));
    assert.equal(f.values.get(JOB_KEY), ['denyReads', 'denyJobRead'].includes(fault) ? queuedJob.id : undefined);
  });
}

test('normal export persists only the acknowledged job ID and a real rejection preserves selection', async t => {
  const normal = fixture();
  t.after(normal.unmount);
  button(selectLift(normal, normal.render()), 'Export ZIP').onPress();
  await tick(); normal.render(); await tick();
  const tree = normal.render();
  assert.match(textContent(tree), /Preparing 1 Saved Lift/);
  assert.equal(normal.values.get(JOB_KEY), queuedJob.id);
  assert.deepEqual(normal.writes.filter(([key]) => key === JOB_KEY), [[JOB_KEY, queuedJob.id]]);
  assert.equal(normal.values.get(OTHER_OWNER_KEY), 'unrelated-job');
  assert.deepEqual(normal.submissions, [{ ids: ['fixture-lift'], token: 'fixture-token' }]);

  const rejected = fixture({ rejectExport: true });
  t.after(rejected.unmount);
  button(selectLift(rejected, rejected.render()), 'Export ZIP').onPress();
  await tick();
  const error = rejected.render();
  assert.match(textContent(error), /Synthetic export rejected/);
  assert.match(textContent(error), /1 selected/);
  assert.equal(button(error, 'Export ZIP').disabled, false);
  assert.equal(rejected.values.has(JOB_KEY), false);
  assert.deepEqual(rejected.polls, []);
});
