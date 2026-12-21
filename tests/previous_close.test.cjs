const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const test = require('node:test');
const vm = require('node:vm');
const html = fs.readFileSync(path.join(__dirname, '..', 'portfolio_template.html'), 'utf8');

function table(sortKey = 'change') {
  const rows = [
    { code: 'A', name: 'up', price: 8233, previousClose: 8133 },
    { code: 'B', name: 'down', price: 8033, previousClose: 8133 },
    { code: 'C', name: 'flat', price: 100, previousClose: 100 },
    { code: 'D', name: 'unknown', price: 100, previousClose: null },
  ];
  let click;
  const header = { dataset: { sort: sortKey }, addEventListener: (event, cb) => { if (event === 'click') click = cb; } };
  const tbl = { querySelectorAll: () => tbl.innerHTML.includes(`data-sort="${sortKey}"`) ? [header] : [] };
  for (const row of rows) Object.assign(row, { qty: 1, target: 25 });
  const context = {
    T: 15, input: { rows: sortKey === 'value' ? rows.map((row, i) => ({ ...row, qty: [1, 2, 7, 0][i] })) : rows, cash: { amount: 0 }, cashLike: [{ code: 'E', name: 'cash-like', qty: 1, price: 110, previousClose: 100 }] },
    document: { getElementById: () => tbl },
    won: String, nf0: { format: String }, nf2: new Intl.NumberFormat('ko-KR', { minimumFractionDigits: 2, maximumFractionDigits: 2 }),
    pct: String, qty2: String, signedPct: String, signedWon: String,
    esc: String,
  };
  const state = html.slice(html.indexOf('const state ='), html.indexOf('// ── scales'));
  const derive = html.slice(html.indexOf('const isLeadAllocatedGroup'), html.indexOf('function applyPending('));
  const render = html.slice(html.indexOf('// ── render: table'), html.indexOf('// ── tooltip'));
  vm.runInNewContext(state + derive + render + '\nfunction render() { renderTable(sorted()); }\nmodel = derive(input); rows = model.rows; moved = {A:"down", B:"up"}; renderTable(rows);', context);
  return { markup: tbl.innerHTML, click: () => { assert.ok(click, `${sortKey} header is sortable`); click(); return tbl.innerHTML; } };
}

test('previous close follows current price, and movement uses the close rather than the last refresh', () => {
  const { markup } = table();
  assert.match(markup, />현재가<\/th><th[^>]*data-sort="change"[^>]*>등락률.*?<\/th><th[^>]*>전일종가<\/th>/);
  const rows = Array.from(markup.matchAll(/<tr\b[^>]*>(.*?)<\/tr>/gs), m => m[1]);
  assert.equal(rows.length, 8);
  for (const row of rows) assert.equal((row.match(/<(?:th|td)\b/g) || []).length, 11);
  assert.match(rows[1], /quote-up[^>]*>8233<\/span><\/td><td[^>]*><span class="quote-up"[^>]*>\+1\.23%<\/span><\/td><td[^>]*>8133<\/td>/);
  assert.match(rows[2], /quote-down[^>]*>8033<\/span><\/td><td[^>]*><span class="quote-down"[^>]*>-1\.23%<\/span><\/td><td[^>]*>8133<\/td>/);
  assert.match(rows[1], /<td[^>]*flash-down[^>]*><span class="quote-up"/);
  assert.doesNotMatch(rows[3], /quote-(up|down)|[▲▼]/);
  assert.match(rows[3], />0\.00%<\/td>/);
  assert.doesNotMatch(rows[4], /quote-(up|down)|[▲▼]/);
  assert.match(rows[4], />—<\/td>/);
  assert.match(rows[5], /quote-up[^>]*>110<\/span><\/td><td[^>]*><span class="quote-up"[^>]*>\+10\.00%<\/span><\/td><td[^>]*>100<\/td>/);
});

test('clicking the change header toggles numeric order and keeps unavailable changes last', () => {
  const { click } = table();
  const codes = markup => [...markup.split('<tbody>')[1].split('</tbody>')[0].matchAll(/data-code="([A-E])"/g)].map(m => m[1]);
  assert.deepEqual(codes(click()), ['E', 'A', 'C', 'B', 'D']);
  assert.deepEqual(codes(click()), ['B', 'C', 'A', 'E', 'D']);
});

test('clicking valuation sorts numeric holdings and keeps deposit and total in the footer', () => {
  const { click } = table('value');
  const codes = (markup, section) => [...markup.split(`<${section}>`)[1].split(`</${section}>`)[0].matchAll(/data-code="([A-Z]+)"/g)].map(m => m[1]);
  const desc = click(), asc = click();
  assert.deepEqual(codes(desc, 'tbody'), ['B', 'A', 'C', 'E', 'D']);
  assert.deepEqual(codes(asc, 'tbody'), ['D', 'E', 'C', 'A', 'B']);
  for (const markup of [desc, asc]) {
    assert.deepEqual(codes(markup, 'tfoot'), ['CASH']);
    assert.match(markup, /<tfoot>[\s\S]*<tr class="total"/);
  }
});
