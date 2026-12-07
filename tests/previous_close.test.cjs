const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const test = require('node:test');
const vm = require('node:vm');
const html = fs.readFileSync(path.join(__dirname, '..', 'portfolio_template.html'), 'utf8');

function table() {
  const rows = [
    { code: 'A', name: 'up', price: 8233, previousClose: 8133 },
    { code: 'B', name: 'down', price: 8033, previousClose: 8133 },
    { code: 'C', name: 'flat', price: 100, previousClose: 100 },
    { code: 'D', name: 'unknown', price: 100, previousClose: null },
  ];
  const tbl = { querySelectorAll: () => [] };
  for (const row of rows) Object.assign(row, { qty: 1, target: 25 });
  const context = {
    T: 15, input: { rows, cash: { amount: 0 }, cashLike: [{ code: 'E', name: 'cash-like', qty: 1, price: 110, previousClose: 100 }] },
    document: { getElementById: () => tbl }, pending: { qty: {} }, state: {}, moved: { A: 'down', B: 'up' },
    won: String, nf0: { format: String }, nf2: new Intl.NumberFormat('ko-KR', { minimumFractionDigits: 2, maximumFractionDigits: 2 }),
    pct: String, qty2: String, signedPct: String, signedWon: String,
    esc: String, grpChip: () => '', onePerGroup: r => r, tableDirty: false,
  };
  const derive = html.slice(html.indexOf('function derive('), html.indexOf('function applyPending('));
  const render = html.slice(html.indexOf('// ── render: table'), html.indexOf('// ── tooltip'));
  vm.runInNewContext(derive + render + '\nconst model = derive(input), rows = model.rows; renderTable(rows);', context);
  return tbl.innerHTML;
}

test('previous close follows current price, and movement uses the close rather than the last refresh', () => {
  const markup = table();
  assert.match(markup, />현재가<\/th><th[^>]*>전일종가<\/th>/);
  const rows = Array.from(markup.matchAll(/<tr\b[^>]*>(.*?)<\/tr>/gs), m => m[1]);
  assert.equal(rows.length, 8);
  for (const row of rows) assert.equal((row.match(/<(?:th|td)\b/g) || []).length, 10);
  assert.match(rows[1], /quote-up[^>]*>8233<span[^>]*>\(▲1\.23%\)<\/span><\/span><\/td><td[^>]*>8133<\/td>/);
  assert.match(rows[2], /quote-down[^>]*>8033<span[^>]*>\(▼1\.23%\)<\/span><\/span><\/td><td[^>]*>8133<\/td>/);
  assert.match(rows[1], /<td[^>]*flash-down[^>]*><span class="quote-up"/);
  assert.doesNotMatch(rows[3], /quote-(up|down)|[▲▼]/);
  assert.doesNotMatch(rows[4], /quote-(up|down)|[▲▼]/);
  assert.match(rows[4], />—<\/td>/);
  assert.match(rows[5], /quote-up[^>]*>110<span[^>]*>\(▲10\.00%\)<\/span><\/span><\/td><td[^>]*>100<\/td>/);
});
