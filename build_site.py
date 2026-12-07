"""
GitHub Pages용 정적 사이트 생성 (GitHub Actions에서 실행)

    python build_site.py                 # portfolios.json 의 모든 포트폴리오 -> _site/

- _site/<id>/index.html : 포트폴리오 화면 (Pages 모드: 1분마다 data.json을 확인해 바뀌면 화면 갱신)
- _site/<id>/data.json  : 현재가 · 보유수량 · 예수금 등 화면 데이터 (templateKey 가 바뀌면 열린 페이지가 새로고침)
- _site/<id>/history.json : 포트폴리오 지수 (목표비중대로 매일 리밸런싱, pf_history.py)
- _site/index.html      : 첫 번째 포트폴리오로 이동
- _site/<예전 id>/       : aliases 에 적은 예전 주소 → 새 주소로 이동 (열려 있던 탭도 계속 갱신되도록 data.json 함께 둠)
여러 포트폴리오에 같은 종목이 있으면 현재가는 한 번만 조회한다.
KIS 앱키는 환경변수로 받는다 (KIS_ENVIRONMENT="모의투자" + KIS_APP_KEY_VTS / KIS_APP_SECRET_VTS).
"""
from __future__ import annotations

import argparse
import html
import json
import sys
from pathlib import Path

import pf_history
import portfolio as pf


def redirect_page(target: str, name: str) -> str:
    t, n = html.escape(target), html.escape(name)
    return f"""<!DOCTYPE html>
<html lang="ko"><head><meta charset="utf-8">
<meta http-equiv="refresh" content="0; url={t}">
<title>포트폴리오 리밸런싱</title></head>
<body><p><a href="{t}">{n} 포트폴리오로 이동</a></p></body></html>
"""


def main(argv=None) -> int:
    p = argparse.ArgumentParser(description="GitHub Pages용 포트폴리오 페이지 생성")
    p.add_argument("--registry", default=str(pf.REGISTRY), help="포트폴리오 목록 (기본 portfolios.json)")
    p.add_argument("--out", default=str(pf.BASE_DIR / "_site"), help="출력 폴더 (기본 _site)")
    p.add_argument("--threshold", type=float, default=pf.DEFAULT_THRESHOLD,
                   help=f"매수/매도 표시 기준 이격률 %% (기본 {pf.DEFAULT_THRESHOLD:g})")
    args = p.parse_args(argv)

    out = Path(args.out)
    try:
        registry = pf.load_registry(Path(args.registry))
        frames = {it["id"]: pf.load_portfolio(it["csv"], use_cash_for_rebalance=it["use_cash_for_rebalance"])
                  for it in registry}
        codes = list(dict.fromkeys(c for df in frames.values() for c in pf.price_codes(df)))
        prices, previous_closes = pf.fetch_quotes(codes, progress=False)
        frames = {k: pf.resolve_linked_targets(df, prices) for k, df in frames.items()}   # 목표비중 연동
    except pf.PortfolioError as e:
        print(f"오류: {e}", file=sys.stderr)
        return 1

    closes = pf_history.load_closes(codes, log=lambda m: print(m, file=sys.stderr))
    # 1단계: 모든 포트폴리오 계산 → 탭에 리밸런싱 필요 여부를 함께 표시
    results = {}
    for it in registry:
        try:
            results[it["id"]] = pf.compute(frames[it["id"]], prices)
        except pf.PortfolioError as e:
            print(f"오류 [{it['name']}]: {e}", file=sys.stderr)
            return 1
    tabs = [{"id": it["id"], "name": it["name"], **pf.rebalance_summary(results[it["id"]][0], args.threshold)}
            for it in registry]

    # 2단계: 포트폴리오별 페이지
    out.mkdir(parents=True, exist_ok=True)
    for it in registry:
        calc, total = results[it["id"]]
        try:
            hist = pf_history.build_index(frames[it["id"]], closes)
        except Exception as e:  # noqa: BLE001 — 지수 차트가 없어도 페이지는 만든다
            print(f"지수 계산 실패 [{it['name']}]: {e!r}", file=sys.stderr)
            hist = None
        payload = pf.build_payload(calc, total, args.threshold, it["csv"].name, it["name"], it["id"], tabs,
                                   previous_closes=previous_closes)
        payload["histKey"] = pf_history.history_key(hist)
        payload["templateKey"] = pf.template_key()
        d = out / it["id"]
        d.mkdir(parents=True, exist_ok=True)
        (d / "index.html").write_text(pf.render_page(payload, mode="pages", history=hist), encoding="utf-8")
        (d / "data.json").write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
        (d / "history.json").write_text(json.dumps(hist, ensure_ascii=False), encoding="utf-8")
        for alias in it["aliases"]:
            a = out / alias
            a.mkdir(parents=True, exist_ok=True)
            (a / "index.html").write_text(redirect_page(f"../{it['id']}/", it["name"]), encoding="utf-8")
            for f in ("data.json", "history.json"):
                (a / f).write_bytes((d / f).read_bytes())
        print(f"\n■ {it['name']}  ({it['id']}/)")
        pf.print_table(calc, total, args.threshold)

    (out / "index.html").write_text(redirect_page(f"{registry[0]['id']}/", registry[0]["name"]), encoding="utf-8")
    (out / ".nojekyll").touch()
    print(f"\n사이트 생성: {out.resolve()} ({len(registry)}개 포트폴리오, 종목 {len(codes)}개 조회)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
