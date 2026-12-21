const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const test = require('node:test');
const vm = require('node:vm');
const html = fs.readFileSync(path.join(__dirname, '..', 'portfolio_template.html'), 'utf8');

const START = '// ── 모바일 스와이프';
const END = '// 좁은 화면';
const swipeSource = html.slice(html.indexOf(START), html.indexOf(END));

function makeLocation(href) {
  const loc = { _href: href };
  Object.defineProperty(loc, 'href', {
    get: () => loc._href,
    set: v => { loc._href = new URL(v, loc._href).href; },
  });
  return loc;
}

const target = { closest: () => null };
const tableTarget = { closest: sel => (sel === '.tbl-wrap, input.edit, textarea, select' ? {} : null) };

function swipeEnv(ids, currentId) {
  const listeners = {};
  const document = {
    activeElement: { matches: () => false },
    addEventListener: (ev, cb) => { (listeners[ev] = listeners[ev] || []).push(cb); },
    querySelector: () => null,
    getElementById: () => null,
  };
  const context = {
    DATA: { id: currentId, portfolios: ids.map(id => ({ id, name: id })) },
    location: makeLocation(`https://example.com/pf_rebalancing/${currentId}/`),
    document,
    window: { addEventListener: () => {} },
    history: { pushState() {} },
    localStorage: { getItem: () => null, setItem() {}, removeItem() {} },
    matchMedia: () => ({ matches: false }),
    fetch: async () => { throw new Error("fetch should be stubbed"); },
    Date,
    URL,
    encodeURIComponent,
  };
  vm.runInNewContext(swipeSource, context);
  const calls = [];
  context.pfGo = (id, dir) => calls.push([id, dir]);   // 실제 전환 대신 호출만 기록
  const fire = (ev, opts) => (listeners[ev] || []).forEach(cb => cb(opts));
  const swipe = (x1, y1, x2, y2, el = target) => {
    fire('touchstart', { touches: [{ clientX: x1, clientY: y1 }], target: el });
    fire('touchend', { changedTouches: [{ clientX: x2, clientY: y2 }] });
  };
  return { context, fire, swipe, calls };
}

test('왼쪽 스와이프는 다음, 오른쪽 스와이프는 이전 포트폴리오를 요청한다', () => {
  const { swipe, calls } = swipeEnv(['a', 'b', 'c'], 'b');
  swipe(300, 300, 180, 300);                       // 왼쪽(다음)
  assert.deepEqual(calls, [['c', 1]]);
  swipe(300, 300, 420, 300);                       // 오른쪽(이전)
  assert.deepEqual(calls, [['c', 1], ['a', -1]]);
});

test('첫 포트폴리오에서 오른쪽, 마지막에서 왼쪽이면 반대쪽 끝으로 순환한다', () => {
  const first = swipeEnv(['a', 'b', 'c'], 'a');
  first.swipe(300, 300, 480, 300);                 // 첫에서 오른쪽(이전) → 마지막
  assert.deepEqual(first.calls, [['c', -1]]);

  const last = swipeEnv(['a', 'b', 'c'], 'c');
  last.swipe(300, 300, 120, 300);                  // 마지막에서 왼쪽(다음) → 첫
  assert.deepEqual(last.calls, [['a', 1]]);
});

test('세로 스크롤과 짧은 움직임은 전환하지 않는다', () => {
  const { swipe, calls } = swipeEnv(['a', 'b'], 'a');
  swipe(300, 200, 320, 500);                       // 세로가 더 긴 드래그
  swipe(300, 300, 280, 300);                       // 20px
  assert.deepEqual(calls, []);
});

test('표(.tbl-wrap) 위에서 시작한 제스처는 전환하지 않는다', () => {
  const { swipe, calls } = swipeEnv(['a', 'b'], 'a');
  swipe(300, 300, 150, 300, tableTarget);
  assert.deepEqual(calls, []);
});

test('화살표 키로도 이동하며, 끝에서는 순환한다. 입력칸에 포커스가 있으면 이동하지 않는다', () => {
  const { context, fire, calls } = swipeEnv(['a', 'b', 'c'], 'b');
  fire('keydown', { key: 'ArrowRight', preventDefault() {} });
  assert.deepEqual(calls, [['c', 1]]);
  fire('keydown', { key: 'ArrowLeft', preventDefault() {} });
  assert.deepEqual(calls, [['c', 1], ['a', -1]]);

  const wrap = swipeEnv(['a', 'b', 'c'], 'a');
  wrap.fire('keydown', { key: 'ArrowLeft', preventDefault() {} });
  assert.deepEqual(wrap.calls, [['c', -1]]);

  const editing = swipeEnv(['a', 'b'], 'b');
  editing.context.document.activeElement = { matches: sel => sel.split(',').some(s => s.trim() === 'input') };
  editing.fire('keydown', { key: 'ArrowLeft', preventDefault() {} });
  assert.deepEqual(editing.calls, []);
});

test('포트폴리오가 하나뿐이면 전환하지 않는다', () => {
  const { context, fire, swipe, calls } = swipeEnv(['only'], 'only');
  fire('keydown', { key: 'ArrowRight', preventDefault() {} });
  swipe(300, 300, 120, 300);
  assert.deepEqual(calls, []);
  assert.equal(context.location.href, 'https://example.com/pf_rebalancing/only/');
});