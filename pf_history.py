"""
포트폴리오 지수 (차트용)

목표비중대로 매일 리밸런싱한 가상 포트폴리오의 가치를 시작일 = 100 으로 계산한다.
    지수(t) = 지수(t-1) × (1 + Σ 목표비중_i × 일간수익률_i)
- 일별 종가: FinanceDataReader CLI(`fdr price <코드>`) — 종목마다 한 번 호출로 상장일부터 전부 받는다.
- 아직 상장 전인 종목이 있는 구간은 상장된 종목의 비중을 늘려 계산 (fullFrom 이전 = 일부 종목만 반영).
  상장된 종목 목표비중 합이 MIN_COVERAGE 미만인 구간은 포트폴리오를 대표하지 못하므로 그리지 않는다.
- 오늘 장중 값은 넣지 않는다 → 화면이 마지막 종가(lastClose)와 현재가로 오늘 값을 계산해 덧붙인다.
- 받은 종가는 .cache/history 에 저장해 하루 한 번만 새로 받는다 (GitHub Actions 에서는 캐시로 유지).
"""
from __future__ import annotations

import io
import json
import shutil
import subprocess
import sys
from datetime import date, datetime
from pathlib import Path

import pandas as pd

import portfolio as pf

CACHE_DIR = pf.BASE_DIR / ".cache" / "history"
MIN_COVERAGE = 0.5      # 상장된 종목의 목표비중 합이 이 비율 이상인 날부터 지수 계산
START = "2000-01-01"
REFETCH_AFTER = "09:05"  # 장 시작 전에 받은 이력이면 장 시작 후 한 번 더 받음 (오늘 거래일 여부 확인용)


def _fdr_bin() -> str | None:
    local = Path(sys.executable).parent / "fdr"
    return str(local) if local.exists() else shutil.which("fdr")


def _fetch(code: str) -> pd.Series:
    exe = _fdr_bin()
    if not exe:
        raise RuntimeError("fdr 명령을 찾을 수 없습니다 (pip install finance-datareader)")
    out = subprocess.run([exe, "price", code, "-s", START, "-f", "csv"],
                         capture_output=True, text=True, timeout=120)
    if out.returncode != 0 or not out.stdout.strip():
        raise RuntimeError((out.stderr or "빈 응답").strip().splitlines()[-1][:200])
    df = pd.read_csv(io.StringIO(out.stdout), usecols=["Date", "Close"], parse_dates=["Date"])
    s = df.dropna().set_index("Date")["Close"].astype(float)
    s = s[s > 0]
    if s.empty:
        raise RuntimeError("가격 이력 없음")
    return s


def _stale(fetched_at: str | None, now: datetime) -> bool:
    if not fetched_at:
        return True
    t = datetime.fromisoformat(fetched_at)
    if t.date() != now.date():
        return True
    cut = now.strftime("%H:%M") >= REFETCH_AFTER > t.strftime("%H:%M")
    return cut


def load_closes(codes: list[str], cache_dir: Path = CACHE_DIR, log=print) -> dict[str, pd.Series]:
    """종목별 일별 종가 (캐시 우선, 하루 한 번 새로 받음). 실패한 종목은 캐시 값 또는 제외."""
    cache_dir.mkdir(parents=True, exist_ok=True)
    meta_path = cache_dir / "meta.json"
    try:
        meta = json.loads(meta_path.read_text(encoding="utf-8"))
    except (FileNotFoundError, json.JSONDecodeError):
        meta = {}
    now = datetime.now()
    out: dict[str, pd.Series] = {}
    fetched = 0
    for code in codes:
        path = cache_dir / f"{code}.csv"
        if path.exists() and not _stale(meta.get(code), now):
            out[code] = pd.read_csv(path, parse_dates=["Date"]).set_index("Date")["Close"]
            continue
        try:
            s = _fetch(code)
            s.rename("Close").rename_axis("Date").to_csv(path)
            meta[code] = now.isoformat(timespec="seconds")
            out[code] = s
            fetched += 1
        except Exception as e:  # noqa: BLE001 — 이력이 없어도 페이지는 만든다
            if path.exists():
                out[code] = pd.read_csv(path, parse_dates=["Date"]).set_index("Date")["Close"]
                log(f"  가격 이력 갱신 실패 {code} (이전 값 사용): {e}")
            else:
                log(f"  가격 이력 없음 {code}: {e}")
    meta_path.write_text(json.dumps(meta, ensure_ascii=False, indent=0), encoding="utf-8")
    if fetched:
        log(f"  가격 이력 {fetched}종목 새로 받음 (캐시 {len(out) - fetched}종목)")
    return out


def build_index(df: pd.DataFrame, closes: dict[str, pd.Series], today: date | None = None) -> dict | None:
    """portfolio.load_portfolio 결과 + 종가 → 화면용 지수 데이터 (계산 불가하면 None)"""
    today = pd.Timestamp(today or date.today())
    stocks = df[df["종목코드"] != pf.CASH_CODE]
    weights = {c: w / 100 for c, w in zip(stocks["종목코드"], stocks["목표비중"]) if w > 0}
    have = {c: closes[c] for c in weights if c in closes and len(closes[c])}
    if not have:
        return None
    total_w = sum(weights.values())

    px = pd.DataFrame(have).sort_index()
    live = bool((px.index == today).any())      # 오늘 거래일 (오늘 봉이 있음) → 화면이 현재가로 오늘 값 계산
    px = px[px.index < today].ffill()
    if len(px) < 2:
        return None
    ret = px.pct_change(fill_method=None)
    w = pd.Series({c: weights[c] for c in px.columns})
    avail_w = ret.notna().mul(w).sum(axis=1)
    coverage = avail_w / total_w
    ok = coverage >= MIN_COVERAGE - 1e-9
    if not ok.any():
        return None
    first = ok.idxmax()                          # 지수 계산 시작(첫 수익률 날짜)
    daily = ret.fillna(0).mul(w).sum(axis=1) / avail_w.where(avail_w > 0) * total_w
    daily = daily.loc[first:].fillna(0)
    base_day = px.index[px.index.get_loc(first) - 1]
    values = pd.concat([pd.Series([100.0], index=[base_day]), 100 * (1 + daily).cumprod()])

    full = coverage.loc[first:] >= 1 - 1e-9
    full_from = full.idxmax() if full.any() else None
    missing = [c for c in weights if c not in have]
    last = px.iloc[-1]
    hist = {
        "dates": [d.strftime("%Y-%m-%d") for d in values.index],
        "values": [round(float(v), 4) for v in values],
        "fullFrom": None if full_from is None or full_from == first else full_from.strftime("%Y-%m-%d"),
        "lastDate": values.index[-1].strftime("%Y-%m-%d"),
        "liveDate": today.strftime("%Y-%m-%d") if live else None,
        "lastClose": {c: float(last[c]) for c in px.columns if pd.notna(last[c])},
        "weights": {c: round(weights[c], 6) for c in px.columns},
        "missing": missing,                       # 이력을 못 받은 종목 (지수에서 빠짐)
        "listed": {c: px[c].first_valid_index().strftime("%Y-%m-%d") for c in px.columns},
        "totalWeight": round(total_w, 6),         # 이력이 없는 종목 포함 목표비중 합 (오늘 값 계산 시 사용)
    }
    hist["key"] = f"{hist['lastDate']}|{hist['liveDate']}|{len(hist['weights'])}|{hist['totalWeight']}"
    return hist


def history_key(hist: dict | None) -> str | None:
    """화면이 이력을 다시 받아야 하는지 판단하는 값"""
    return hist.get("key") if hist else None


if __name__ == "__main__":   # 확인용: python pf_history.py [CSV]
    csv_path = Path(sys.argv[1]) if len(sys.argv) > 1 else pf.default_csv()
    d = pf.load_portfolio(csv_path)
    h = build_index(d, load_closes(pf.stock_codes(d)))
    if not h:
        print("지수를 계산할 수 없습니다.")
    else:
        print(f"{h['dates'][0]} ~ {h['lastDate']} ({len(h['dates'])}일) · 전 종목 포함 {h['fullFrom'] or '처음부터'}"
              f" · 마지막 {h['values'][-1]:.2f} · 오늘 거래일 {h['liveDate']}")
