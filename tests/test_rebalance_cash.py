import unittest
from pathlib import Path

import portfolio as pf


class RebalanceCashTests(unittest.TestCase):
    path = Path(__file__).resolve().parents[1] / 'portfolios' / 'kiwoom-pension-park.csv'
    prices = {'456880': 11680, '292190': 36315, '148020': 82100, '379780': 20720,
              '368590': 25915, '399110': 18160, '479080': 52745}

    def test_park_portfolio_spends_cash_on_target_allocations(self):
        calc, total = pf.compute(pf.load_portfolio(self.path), self.prices)
        rows = calc.set_index('종목코드')
        cash = rows.at['CASH', '보유수량']
        self.assertAlmostEqual(rows['매매금액'].sum(), cash)
        row = rows.loc['368590']
        expected = (total * row['목표비중'] / 100) - row['평가액']
        self.assertAlmostEqual(row['매매금액'], expected)
        self.assertAlmostEqual(row['매매수량'], expected / row['현재가'])
        self.assertNotIn('479080', rows.index)
        self.assertTrue(pf.build_payload(calc, total, 15, self.path.name)['useCashForRebalance'])

    def test_every_registered_portfolio_allocates_its_cash(self):
        entries = pf.load_registry()
        frames = {it['id']: pf.load_portfolio(it['csv']) for it in entries}
        prices = {code: 1000 for df in frames.values() for code in pf.price_codes(df)}
        for it in entries:
            with self.subTest(portfolio=it['id']):
                self.assertTrue(it['use_cash_for_rebalance'])
                df = pf.resolve_linked_targets(frames[it['id']], prices)
                calc, total = pf.compute(df, prices)
                payload = pf.build_payload(calc, total, 15, it['csv'].name)
                self.assertTrue(payload['useCashForRebalance'])
                trades = {(('group', r['group']) if r['group'] and r['group'] not in pf.LEAD_ALLOCATED_GROUPS else ('code', r['code'])): r['tradeAmt']
                          for r in payload['rows']}
                self.assertAlmostEqual(sum(trades.values()), payload['cash']['amount'], places=4)

    def test_explicit_opt_out_keeps_cash_out_of_trades(self):
        df = pf.load_portfolio(self.path, use_cash_for_rebalance=False)
        calc, _ = pf.compute(df, self.prices)
        self.assertAlmostEqual(calc['매매금액'].sum(), 0)

    def test_cash_only_portfolio_can_allocate_its_cash(self):
        df = pf.load_portfolio(self.path)
        df.loc[df['종목코드'] != 'CASH', '보유수량'] = 0
        calc, _ = pf.compute(df, self.prices)
        cash = df.loc[df['종목코드'] == 'CASH', '보유수량'].item()
        self.assertAlmostEqual(calc['매매금액'].sum(), cash)

    def test_accepted_weight_rounding_does_not_overspend_cash(self):
        df = pf.load_portfolio(self.path)
        df.loc[df['종목코드'] == '368590', '목표비중'] += 0.005
        calc, _ = pf.compute(df, self.prices)
        cash = df.loc[df['종목코드'] == 'CASH', '보유수량'].item()
        self.assertAlmostEqual(calc['매매금액'].sum(), cash)
