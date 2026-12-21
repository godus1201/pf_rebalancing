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
  const derive = html.slice(html.indexOf('function derive('), html.indexOf('function applyPending('));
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

test('묶음 행의 목표 비중은 배분 기준이라 그룹 합과 CSV 합이 같고, 단독 기준은 별도 값', () => {
  const { markup, modelRows } = render([
    { code: 'A', name: 'ACE KRX금현물', price: 100, previousClose: 100, qty: 20, target: 20.40, group: '금' },
    { code: 'B', name: 'SOL 국제금', price: 100, previousClose: 100, qty: 2, target: 2.26, group: '금' },
    { code: 'C', name: '기타', price: 100, previousClose: 100, qty: 77.34, target: 77.34 },
  ]);
  const bundle = modelRows.filter(r => r.group === '금');
  const allocationSum = bundle.reduce((s, r) => s + r.target, 0);
  const soloSum = bundle.reduce((s, r) => s + r.soloTarget, 0);
  assert.ok(Math.abs(allocationSum - 22.66) < 1e-9, `묶음 배분 합 ${allocationSum} != 22.66`);
  // 단독 기준 합 = 2*묶음 목표 - 묶음 실제
  assert.ok(Math.abs(soloSum - (2 * 22.66 - 2200 / 9934 * 100)) < 1e-6, `단독 기준 합 ${soloSum}`);
  // 화면 합계는 배분값 기준 100
  const { target } = columnSums(markup);
  assert.ok(Math.abs(target - 100) < 1e-6, `합계 목표 ${target} != 100`);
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