const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const test = require('node:test');
const vm = require('node:vm');
const html = fs.readFileSync(path.join(__dirname, '..', 'portfolio_template.html'), 'utf8');

function render(rows) {
  let click;
  const header = { dataset: { sort: 'change' }, addEventListener: (event, cb) => { if (event === 'click') click = cb; } };
  const tbl = { querySelectorAll: () => tbl.innerHTML.includes('data-sort="change"') ? [header] : [] };
  const context = {
    T: 15, input: { rows, cash: { amount: 0 }, cashLike: [] },
    document: { getElementById: () => tbl },
    won: String, nf0: { format: String }, nf2: new Intl.NumberFormat('ko-KR', { minimumFractionDigits: 2, maximumFractionDigits: 2 }),
    pct: String, qty2: String, signedPct: String, signedWon: String, esc: String,
  };
  const state = html.slice(html.indexOf('const state ='), html.indexOf('// ── scales'));
  const derive = html.slice(html.indexOf('const isLeadAllocatedGroup'), html.indexOf('function applyPending('));
  const render = html.slice(html.indexOf('// ── render: table'), html.indexOf('// ── tooltip'));
  vm.runInNewContext(state + derive + render + '\nfunction render() { renderTable(sorted()); }\nmodel = derive(input); rows = model.rows; globalThis.__modelRows = model.rows; renderTable(rows);', context);
  return { markup: tbl.innerHTML, modelRows: context.__modelRows };
}

// 표의 tbody에서 목표/실제 비중 셀을 숫자로 읽고, 합계 행의 두 숫자와 비교
function columnSums(markup) {
  const body = markup.match(/<tbody>([\s\S]*?)<\/tbody>/)[1];
  let target = 0, actual = 0;
  for (const tr of body.match(/<tr\b[^>]*>([\s\S]*?)<\/tr>/g)) {
    const cells = [...tr.matchAll(/<td[^>]*>([\s\S]*?)<\/td>/g)].map(m => m[1]);
    target += parseFloat(cells[0]);
    actual += parseFloat(cells[1]);
  }
  const total = markup.match(/<tr class="total"[^>]*>([\s\S]*?)<\/tr>/)[1];
  const cells = [...total.matchAll(/<td[^>]*>([\s\S]*?)<\/td>/g)].map(m => m[1]);
  return { target: parseFloat(cells[0]), actual: parseFloat(cells[1]), bodyTarget: target, bodyActual: actual };
}

test('합계는 화면에 표시된 목표·실제 비중 열의 합과 같다', () => {
  const { markup } = render([
    { code: 'A', name: 'ACE KRX금현물', price: 100, previousClose: 100, qty: 20, target: 20.40, group: '금' },
    { code: 'B', name: 'SOL 국제금', price: 100, previousClose: 100, qty: 2, target: 2.26, group: '금' },
    { code: 'C', name: '기타', price: 100, previousClose: 100, qty: 77.34, target: 77.34 },
  ]);
  const { target, actual, bodyTarget, bodyActual } = columnSums(markup);
  assert.ok(Math.abs(target - bodyTarget) < 1e-6, `합계 목표 ${target} != 열 합 ${bodyTarget}`);
  assert.ok(Math.abs(actual - bodyActual) < 1e-6, `합계 실제 ${actual} != 열 합 ${bodyActual}`);
});

test('대표 배분 묶음의 목표·이격률 렌더링은 CSV 순서나 배분이 아니라 실제비중을 따른다', () => {
  for (const [amount, initial, quantities, group] of [
    [22.66, [20.4, 2.26], [3, 25], '금'],
    [15, [9.31, 4.19, 1.5], [2, 4, 12], '금'],
    [20, [15.57, 4.43], [5, 17], '국내주식'],
  ]) {
    const rows = quantities.map((qty, i) => ({ code: `G${i}`, name: `${group}${i}`, group, price: 100, qty, target: initial[i] }));
    rows.push({ code: 'X', name: '기타', price: 100, qty: 100 - quantities.reduce((a, b) => a + b), target: 100 - amount });
    const { markup, modelRows } = render(rows);
    const lead = quantities.length - 1;
    const target = amount - quantities.slice(0, lead).reduce((a, b) => a + b, 0);
    const near = (a, b) => assert.ok(Math.abs(a - b) < 1e-8, `${a} != ${b}`);
    for (let i = 0; i < lead; i++) {
      near(modelRows[i].actual, quantities[i]);
      assert.equal(modelRows[i].target, modelRows[i].actual);
      assert.equal(modelRows[i].dev, 0);
      assert.equal(modelRows[i].tradeAmt, 0);
      assert.equal(modelRows[i].signal, 'hold');
      assert.match(markup, new RegExp(`data-i="${i}"><td class="num ">${modelRows[i].actual}</td><td class="num ">${modelRows[i].actual}</td><td class="num dev">0</td>`));
    }
    near(modelRows[lead].target, target);
    near(modelRows[lead].dev, (quantities[lead] - target) / target * 100);
    near(modelRows[lead].tradeAmt, (amount - quantities.reduce((a, b) => a + b)) * 100);
    near(columnSums(markup).target, 100);
    const footer = markup.match(/<tr class="total"[^>]*>([\s\S]*?)<\/tr>/)[1];
    near(Number([...footer.matchAll(/<td[^>]*>([^<]*)<\/td>/g)][4][1]), 0);
  }
});

test('금 묶음의 대표 보유량을 넘는 매도는 분할 필요로 표시한다', () => {
  const { markup, modelRows } = render([
    { code: 'A', name: '대표', group: '금', price: 100, qty: 20, target: 5 },
    { code: 'B', name: '소수', group: '금', price: 100, qty: 15, target: 5 },
    { code: 'C', name: '기타', price: 100, qty: 65, target: 90 },
  ]);
  assert.ok(Math.abs(modelRows[0].target + 5) < 1e-9);
  assert.equal(modelRows[0].dev, null);
  assert.equal(modelRows[0].needsSplitTrade, true);
  assert.match(markup, /산정 불가/);
  assert.match(markup, /분할 필요/);
  assert.equal(modelRows[1].dev, 0);
});

test('묶음이 없으면 목표·실제 합계는 각각 100% 이다', () => {
  const { markup } = render([
    { code: 'A', name: 'A', price: 100, previousClose: 100, qty: 20, target: 20.40 },
    { code: 'B', name: 'B', price: 100, previousClose: 100, qty: 2, target: 2.26 },
    { code: 'C', name: 'C', price: 100, previousClose: 100, qty: 77.34, target: 77.34 },
  ]);
  const { target, actual } = columnSums(markup);
  assert.ok(Math.abs(target - 100) < 1e-6, `목표 합계 ${target}`);
  assert.ok(Math.abs(actual - 100) < 1e-6, `실제 합계 ${actual}`);
});