const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const test = require('node:test');
const vm = require('node:vm');
const html = fs.readFileSync(path.join(__dirname, '..', 'portfolio_template.html'), 'utf8');
const derive = vm.runInNewContext('let T = 15; ' + html.slice(html.indexOf('const isLeadAllocatedGroup'), html.indexOf('function applyPending(')) + '; derive');
const rows = [{ code: 'A', target: 50, qty: 60, price: 10 }, { code: 'B', target: 50, qty: 40, price: 10 }];
const totalTrade = model => model.rows.reduce((total, row) => total + row.tradeAmt, 0);

test('cash edits change the funded trades without changing current stock weights', () => {
  const input = { rows, cash: { amount: 400 }, cashLike: [{ code: 'C', qty: 30, price: 10 }], useCashForRebalance: true };
  const model = derive(input);
  assert.equal(model.rows[0].actual, 60);
  assert.equal(model.rows[0].tradeAmt, 100);
  assert.equal(model.rows[0].tradeQty, 10);
  assert.notEqual(model.rows[0].signal, 'sell');
  assert.equal(totalTrade(model), 400);
  input.cash.amount = 600;
  assert.equal(totalTrade(derive(input)), 600);
});

test('cash does not affect trade totals without opt-in', () => {
  assert.ok(Math.abs(totalTrade(derive({ rows, cash: { amount: 400 } }))) < 1e-9);
});

test('grouped trades spend the deposit only once per group', () => {
  const groupRows = rows.map(row => ({ ...row, group: 'same' }));
  const model = derive({ rows: groupRows, cash: { amount: 400 }, useCashForRebalance: true });
  assert.equal(model.rows[0].tradeAmt, 400);
  assert.equal(model.rows[1].tradeAmt, 400);
});

test('gold follows the largest actual weight after a quantity edit and retains the configured pool', () => {
  const input = { rows: [
    { code: 'A', group: '금', target: 18, configuredTarget: 10, qty: 20, price: 10 },
    { code: 'B', group: '금', target: 2, configuredTarget: 10, qty: 10, price: 10 },
    { code: 'C', target: 80, qty: 70, price: 10 },
  ], cash: { amount: 1000 }, useCashForRebalance: true };
  let model = derive(input);
  assert.equal(model.rows[0].target, 10);
  assert.equal(model.rows[0].dev, 100);
  assert.equal(model.rows[0].signal, 'buy'); // Funded trade direction can differ from the weight gap.
  assert.equal(model.rows[1].dev, 0);
  assert.ok(Math.abs(totalTrade(model) - input.cash.amount) < 1e-9);
  input.rows[1].qty = 25;
  model = derive(input);
  assert.equal(model.rows[0].dev, 0);
  assert.equal(model.rows[0].target, model.rows[0].actual);
  assert.equal(model.rows[0].tradeAmt, 0);
  assert.ok(Math.abs(model.rows[1].target + model.rows[0].target - 20) < 1e-9);
  assert.ok(Math.abs(totalTrade(model) - input.cash.amount) < 1e-9);
});

test('legacy portfolios with zero holdings still show positive targets as underweight', () => {
  const model = derive({ rows: rows.map(row => ({ ...row, qty: 0 })), cash: { amount: 400 } });
  assert.equal(model.rows[0].dev, -100);
  assert.equal(model.rows[0].signal, 'buy');
});

test('accepted target rounding does not cause cash overspending', () => {
  const adjusted = [rows[0], { ...rows[1], target: 50.005 }];
  const model = derive({ rows: adjusted, cash: { amount: 400 }, useCashForRebalance: true });
  assert.ok(Math.abs(totalTrade(model) - 400) < 1e-9);
});
