import unittest

import pandas as pd

import portfolio as pf


class GoldBundleTests(unittest.TestCase):
    def test_trade_direction_uses_cash_and_payload_preserves_near_ties(self):
        frame = pd.DataFrame({
            '종목코드': ['A', 'B', 'C', 'CASH'], '종목명': ['A', 'B', 'C', '예수금'],
            '목표비중': [10, 10, 80, 0], '보유수량': [15.0000001, 15.0000002, 70, 1000],
            '묶음': ['금', '금', '', ''], '구분': ['', '', '', ''],
        })
        frame.attrs['use_cash_for_rebalance'] = True
        calc, total = pf.compute(frame, {'A': 10, 'B': 10, 'C': 10})
        a, b, _ = pf.build_payload(calc, total, 15, 'fixture')['rows']
        self.assertGreater(b['qty'], a['qty'])
        self.assertEqual((a['signal'], a['dev'], a['tradeAmt']), ('hold', 0, 0))
        self.assertGreater(b['dev'], 15)
        self.assertGreater(b['tradeAmt'], 0)
        self.assertEqual(b['signal'], 'buy')
        self.assertEqual(pf.rebalance_summary(calc, 15)['buy'], 2)

    def test_kb_cma_domestic_equity_keeps_its_twenty_percent_pool(self):
        entry = next(it for it in pf.load_registry() if it['id'] == 'kb-cma')
        frame = pf.load_portfolio(entry['csv'])
        prices = dict.fromkeys(pf.price_codes(frame), 1000)
        prices.update({'361580': 1000, '496080': 3000})
        calc, total = pf.compute(frame, prices)
        rows = pf.build_payload(calc, total, 15, 'kb-cma')['rows']
        leader = max((r for r in rows if r['group'] == '국내주식'), key=lambda r: r['value'])
        follower = next(r for r in rows if r['group'] == '국내주식' and r is not leader)
        self.assertEqual(leader['code'], '496080')
        self.assertEqual((follower['target'], follower['dev']), (follower['actual'], 0))
        self.assertAlmostEqual(leader['target'], 20 - follower['actual'], places=5)
        self.assertAlmostEqual(leader['dev'], (leader['actual'] - leader['target']) / leader['target'] * 100, places=4)

    def test_actual_weights_drive_gold_allocation_in_every_registered_portfolio(self):
        entries = pf.load_registry()
        frames = {it['id']: pf.load_portfolio(it['csv']) for it in entries}
        prices = {code: 1000 + 500 * i for i, code in enumerate(sorted({
            code for frame in frames.values() for code in pf.price_codes(frame)
        }))}
        for portfolio, frame in frames.items():
            with self.subTest(portfolio=portfolio):
                frame = pf.resolve_linked_targets(frame, prices)
                calc, total = pf.compute(frame, prices)
                rows = pf.build_payload(calc, total, 15, portfolio)['rows']
                stock_total = sum(r['value'] for r in rows)
                gold = [r for r in rows if r['group'] == '금']
                if not gold:
                    continue
                pool = frame.loc[frame[pf.GROUP_COLUMN] == '금', '목표비중'].sum()
                self.assertAlmostEqual(sum(r['target'] for r in gold), pool, places=5)
                lead = max(gold, key=lambda r: r['value'])
                other_weights = sum(r['value'] / stock_total * 100 for r in gold if r is not lead)
                self.assertAlmostEqual(lead['target'], pool - other_weights, places=5)
                lead_target = pool - other_weights
                if lead_target > 0:
                    expected_dev = (lead['value'] / stock_total * 100 - lead_target) / lead_target * 100
                    self.assertAlmostEqual(lead['dev'], expected_dev, places=5)
                else:
                    self.assertIsNone(lead['dev'])
                for r in gold:
                    self.assertAlmostEqual(r['actual'], r['value'] / stock_total * 100, places=5)
                    if r is not lead:
                        self.assertEqual((r['target'], r['dev'], r['tradeAmt'], r['signal']),
                                         (r['actual'], 0, 0, 'hold'))
                self.assertAlmostEqual(sum(r['configuredTarget'] for r in gold), pool, places=5)
                expected = dict(buy=0, sell=0)
                seen = set()
                for r in rows:
                    if r['group'] and r['group'] not in pf.LEAD_ALLOCATED_GROUPS:
                        if r['group'] in seen:
                            continue
                        seen.add(r['group'])
                    if r['signal'] in expected:
                        expected[r['signal']] += 1
                self.assertEqual(pf.rebalance_summary(calc, 15), expected)
