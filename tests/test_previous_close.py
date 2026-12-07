import unittest

import portfolio as pf


class PreviousCloseTests(unittest.TestCase):
    def test_kis_quote_uses_reported_close_or_signed_daily_change(self):
        examples = [
            ({'stck_prdy_clpr': '100', 'prdy_vrss': '20'}, 100),
            ({'prdy_vrss': '5', 'prdy_vrss_sign': '2'}, 100),
            ({'prdy_vrss': '5', 'prdy_vrss_sign': '5'}, 110),
            ({'prdy_vrss': '-5', 'prdy_vrss_sign': '5'}, 110),
            ({'prdy_vrss': '0', 'prdy_vrss_sign': '3'}, 105),
            ({'prdy_vrss': 'bad'}, None),
            ({'prdy_vrss': '5'}, None),
            ({'prdy_vrss': '5', 'prdy_vrss_sign': '3'}, None),
            ({'prdy_vrss': '105', 'prdy_vrss_sign': '2'}, None),
            ({}, None),
        ]
        for quote, expected in examples:
            with self.subTest(quote=quote):
                self.assertEqual(pf.previous_close(quote, 105), expected)

    def test_payload_carries_close_for_stocks_and_cash_like_only(self):
        df = pf.load_portfolio(pf.BASE_DIR / 'portfolios' / 'kiwoom-pension-park.csv')
        codes = pf.price_codes(df)
        df.loc[df['종목코드'] == codes[0], ['구분', '목표비중']] = [pf.CASH_LIKE, 0.0]
        rest = df['종목코드'].isin(codes[1:])
        df.loc[rest, '목표비중'] *= 100 / df.loc[rest, '목표비중'].sum()
        calc, total = pf.compute(df, dict.fromkeys(codes, 105))
        payload = pf.build_payload(calc, total, 15, 'test', previous_closes={codes[0]: 100, codes[1]: 110})
        self.assertEqual(payload['cashLike'][0]['previousClose'], 100)
        self.assertEqual(payload['rows'][0]['previousClose'], 110)
        self.assertIsNone(payload['rows'][1]['previousClose'])
        self.assertNotIn('previousClose', payload['cash'])
