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
  };
  const context = {
    DATA: { id: currentId, portfolios: ids.map(id => ({ id, name: id })) },
    location: makeLocation(`https://example.com/pf_rebalancing/${currentId}/`),
    document,
    Date,
    URL,
    encodeURIComponent,
  };
  vm.runInNewContext(swipeSource, context);
  const fire = (ev, opts) => (listeners[ev] || []).forEach(cb => cb(opts));
  const swipe = (x1, y1, x2, y2, el = target) => {
    fire('touchstart', { touches: [{ clientX: x1, clientY: y1 }], target: el });
    fire('touchend', { changedTouches: [{ clientX: x2, clientY: y2 }] });
  };
  return { context, fire, swipe };
}

test('왼쪽 스와이프는 다음 포트폴리오, 오른쪽 스와이프는 이전 포트폴리오로 이동', () => {
  const { context, swipe } = swipeEnv(['a', 'b', 'c'], 'b');
  swipe(300, 300, 180, 300);                       // 왼쪽으로 밀기
  assert.equal(context.location.href, 'https://example.com/pf_rebalancing/c/');
  swipe(300, 300, 420, 300);                       // 오른쪽으로 밀기
  assert.equal(context.location.href, 'https://example.com/pf_rebalancing/a/');
});

test('세로 스크롤과 짧은 움직임은 넘어가지 않는다', () => {
  const { context, swipe } = swipeEnv(['a', 'b'], 'a');
  swipe(300, 200, 320, 500);                       // 세로가 더 긴 드래그
  assert.equal(context.location.href, 'https://example.com/pf_rebalancing/a/');
  swipe(300, 300, 280, 300);                       // 20px
  assert.equal(context.location.href, 'https://example.com/pf_rebalancing/a/');
});

test('표(.tbl-wrap) 위에서 시작한 제스처는 페이지를 넘기지 않는다', () => {
  const { context, swipe } = swipeEnv(['a', 'b'], 'a');
  swipe(300, 300, 150, 300, tableTarget);
  assert.equal(context.location.href, 'https://example.com/pf_rebalancing/a/');
});

test('첫·마지막 포트폴리오에서는 더 넘어가지 않는다', () => {
  const first = swipeEnv(['a', 'b'], 'a');
  first.swipe(300, 300, 480, 300);                       // 첫 포트폴리오에서 오른쪽(이전)
  assert.equal(first.context.location.href, 'https://example.com/pf_rebalancing/a/');

  const last = swipeEnv(['a', 'b'], 'b');
  last.swipe(300, 300, 120, 300);                        // 마지막 포트폴리오에서 왼쪽(다음)
  assert.equal(last.context.location.href, 'https://example.com/pf_rebalancing/b/');
});

test('화살표 키로도 이동하며, 입력칸에 포커스가 있으면 이동하지 않는다', () => {
  const { context, fire } = swipeEnv(['a', 'b'], 'a');
  fire('keydown', { key: 'ArrowRight', preventDefault() {} });
  assert.equal(context.location.href, 'https://example.com/pf_rebalancing/b/');

  const editing = swipeEnv(['a', 'b'], 'b');
  editing.context.document.activeElement = { matches: sel => sel.split(',').some(s => s.trim() === 'input') };
  editing.fire('keydown', { key: 'ArrowLeft', preventDefault() {} });
  assert.equal(editing.context.location.href, 'https://example.com/pf_rebalancing/b/');

  const normal = swipeEnv(['a', 'b'], 'b');
  normal.fire('keydown', { key: 'ArrowLeft', preventDefault() {} });
  assert.equal(normal.context.location.href, 'https://example.com/pf_rebalancing/a/');
});

test('포트폴리오가 하나뿐이면 키보드 화살표도 넘어가지 않는다', () => {
  const { context, fire } = swipeEnv(['only'], 'only');
  fire('keydown', { key: 'ArrowRight', preventDefault() {} });
  assert.equal(context.location.href, 'https://example.com/pf_rebalancing/only/');
});