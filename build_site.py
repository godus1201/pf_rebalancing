"""
GitHub Pages용 정적 사이트 생성 (GitHub Actions에서 실행)

    python build_site.py                 # portfolio.csv -> _site/index.html, _site/data.json

- index.html : 리포트 화면 (Pages 모드: 1분마다 data.json을 확인해 바뀌면 화면 갱신)
- data.json  : 현재가 · 보유수량 · 예수금 등 화면 데이터
KIS 앱키는 환경변수로 받는다 (KIS_ENVIRONMENT="모의투자" + KIS_APP_KEY_VTS / KIS_APP_SECRET_VTS).
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

import portfolio as pf


def main(argv=None) -> int:
    p = argparse.ArgumentParser(description="GitHub Pages용 포트폴리오 페이지 생성")
    p.add_argument("csv", nargs="?", default=str(pf.BASE_DIR / "portfolio.csv"), help="포트폴리오 CSV")
    p.add_argument("--out", default=str(pf.BASE_DIR / "_site"), help="출력 폴더 (기본 _site)")
    p.add_argument("--threshold", type=float, default=20.0, help="매수/매도 표시 기준 이격률 %% (기본 20)")
    p.add_argument("--name", default=pf.DEFAULT_NAME, help=f"포트폴리오 이름 (기본 {pf.DEFAULT_NAME})")
    args = p.parse_args(argv)

    csv_path, out = Path(args.csv), Path(args.out)
    try:
        df = pf.load_portfolio(csv_path)
        prices = pf.fetch_prices(pf.stock_codes(df), progress=False)
        calc, total = pf.compute(df, prices)
    except pf.PortfolioError as e:
        print(f"오류: {e}", file=sys.stderr)
        return 1

    payload = pf.build_payload(calc, total, args.threshold, csv_path.name, args.name)
    out.mkdir(parents=True, exist_ok=True)
    (out / "index.html").write_text(pf.render_page(payload, mode="pages"), encoding="utf-8")
    (out / "data.json").write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
    (out / ".nojekyll").touch()

    pf.print_table(calc, total, args.threshold)
    print(f"\n사이트 생성: {out.resolve()} (시세 기준 {payload['asOf']})")
    return 0


if __name__ == "__main__":
    sys.exit(main())
