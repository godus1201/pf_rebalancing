"""
포트폴리오 리밸런싱 시각화

포트폴리오 CSV(종목코드, 종목명, 목표비중, 보유수량[, 묶음])를 읽어 kis_utils로 현재가를 조회하고
실제비중 · 이격률 · 매매금액 · 매매수량을 계산해 HTML 리포트로 저장한다.
포트폴리오 목록은 portfolios.json (id, 이름, CSV 경로).

예수금은 종목코드 CASH 행으로 적는다 (보유수량 = 금액(원), 목표비중은 보통 0).
    CASH,예수금,0,1500000
묶음: 같은 묶음 이름을 적은 종목들은 목표비중 합계로 관리한다 (예: 금현물 + 국제금 = 22.66%).
    금·국내주식 묶음은 실제비중이 가장 큰 종목에 목표 차이와 묶음 매매금액을 반영한다.
    다른 묶음의 이격률 · 매매금액은 묶음 전체 기준이다.
목표출처: 목표비중을 다른 포트폴리오의 실제비중에 연동 (예: "shinhan-cma:449170+157450" = 두 종목 실제비중 합).
    목표출처가 있는 포트폴리오는 계산할 때마다 목표비중이 원본 포트폴리오의 현재 실제비중으로 바뀐다.
구분=현금성: 리밸런싱 대상은 아니지만 보유 중인 상품 (예: 머니마켓 ETF). 현재가로 평가해 총평가액에 넣고
    예수금처럼 취급한다 (목표비중 0, 차트 · 지수 · 매수/매도 신호에서 제외).

    .venv/bin/python portfolio.py                       # 첫 번째 포트폴리오 -> portfolios/<id>.html
    .venv/bin/python portfolio.py my.csv -o out.html    # 다른 파일
    .venv/bin/python portfolio.py --threshold 15        # 매수/매도 기준 이격률(%) 변경

계산식 (투자평가액 = 종목 평가액 합, 예수금 · 현금성 제외 / 총평가액 = 투자평가액 + 현금성 + 예수금)
    평가액   = 보유수량 * 현재가
    실제비중 = 평가액 / 투자평가액
    이격률   = (현재 평가액 - 목표금액) / 목표금액   (+ 초과 보유 → 매도, − 부족 → 매수)
    (묶음 종목: 실제·목표비중을 묶음 합계로 계산, 각 종목의 목표 = 묶음 목표 - 나머지 종목 실제비중)
    매매금액 = 목표비중 * 매매 기준 평가액 - 현재 평가액
    (use_cash_for_rebalance 설정 시 매매 기준 평가액 = 투자평가액 + 예수금)
    매매수량 = 매매금액 / 현재가
"""
from __future__ import annotations

import argparse
import csv
import hashlib
import io
import json
import os
import math
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime
from pathlib import Path

import pandas as pd

BASE_DIR = Path(__file__).resolve().parent
TEMPLATE = BASE_DIR / "portfolio_template.html"
REGISTRY = BASE_DIR / "portfolios.json"
REQUIRED_COLUMNS = ["종목코드", "종목명", "목표비중", "보유수량"]
GROUP_COLUMN = "묶음"     # 선택 컬럼: 같은 이름끼리 목표비중을 합쳐서 관리
KIND_COLUMN = "구분"      # 선택 컬럼: "현금성" = 리밸런싱 대상 아닌 보유 상품 (예수금처럼 취급)
CASH_LIKE = "현금성"
SOURCE_COLUMN = "목표출처"  # 선택 컬럼: "<포트폴리오 id>:<종목코드>+<종목코드>" → 그 실제비중 합을 목표비중으로
WEIGHT_TOLERANCE = 0.01  # 목표비중 합계 허용 오차(%p)
DEFAULT_THRESHOLD = 15.0  # 리밸런싱 기준 이격률 ±% (넘으면 매수/매도 표시)
CASH_CODE = "CASH"       # 예수금 행의 종목코드 (보유수량 = 금액, 현재가 = 1)
CASH_NAME = "예수금"
DEFAULT_NAME = "포트폴리오"   # portfolios.json 에 없는 CSV의 기본 이름
_CSV_LOCK = threading.Lock()

# KIS API 호출 제한 대응
# 계좌/앱키마다 허용량이 달라(측정 결과 이 계정은 동시 1~2건 수준) 고정값 대신
# 요청 시작 간격을 자동 조절한다: 거절(EGW00201)되면 늘리고, 성공하면 조금씩 줄인다.
START_INTERVAL = 0.5   # 초기 요청 간격(초)
MIN_INTERVAL = 0.05    # 가장 빠른 간격
MAX_INTERVAL = 3.0     # 가장 느린 간격
MAX_RETRY = 6
MAX_WORKERS = 4        # 동시에 응답을 기다리는 최대 요청 수


class PortfolioError(Exception):
    """사용자에게 그대로 보여줄 수 있는 오류"""


def load_registry(path: Path = REGISTRY) -> list[dict]:
    """portfolios.json → [{"id", "name", "csv": Path, "aliases": [예전 id]}, ...]"""
    try:
        items = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        raise PortfolioError(f"포트폴리오 목록 파일이 없습니다: {path}")
    except json.JSONDecodeError as e:
        raise PortfolioError(f"{path.name} 형식 오류: {e}")
    out, seen = [], set()
    for it in items:
        pid, name, csv_rel = (str(it.get(k) or "").strip() for k in ("id", "name", "csv"))
        if not pid or not name or not csv_rel:
            raise PortfolioError(f"{path.name}: id, name, csv 가 모두 필요합니다 ({it})")
        aliases = [str(a).strip() for a in (it.get("aliases") or []) if str(a).strip()]
        for a in [pid, *aliases]:
            if not all(c.isalnum() or c in "-_" for c in a) or a in seen:
                raise PortfolioError(f"{path.name}: id/aliases '{a}' 는 영문·숫자·-·_ 만, 중복 없이 쓰세요.")
            seen.add(a)
        out.append({"id": pid, "name": name, "csv": (path.parent / csv_rel).resolve(),
                    "aliases": aliases, "use_cash_for_rebalance": it.get("use_cash_for_rebalance", True) is True})
    if not out:
        raise PortfolioError(f"{path.name} 에 포트폴리오가 없습니다.")
    return out


def default_csv() -> Path:
    try:
        return load_registry()[0]["csv"]
    except PortfolioError:
        return BASE_DIR / "portfolio.csv"


def registry_item_for(csv_path: Path) -> dict:
    csv_path = csv_path.resolve()
    try:
        return next((p for p in load_registry() if p["csv"] == csv_path), {})
    except PortfolioError:
        return {}


def name_for(csv_path: Path) -> str:
    return registry_item_for(Path(csv_path)).get("name", DEFAULT_NAME)


# ──────────────────────────────────────────────────────────────
# 입력
# ──────────────────────────────────────────────────────────────
def _to_number(value, column: str, row_name: str) -> float:
    text = "" if pd.isna(value) else str(value).strip().replace(",", "").replace("%", "")
    try:
        number = float(text)
        if math.isnan(number) or math.isinf(number):
            raise ValueError
        return number
    except ValueError:
        raise PortfolioError(f"[{row_name}] {column} 값 '{value}'를 숫자로 읽을 수 없습니다.")


def load_portfolio(path: Path, *, use_cash_for_rebalance: bool | None = None) -> pd.DataFrame:
    if not path.exists():
        raise PortfolioError(f"포트폴리오 파일이 없습니다: {path}")
    df = pd.read_csv(path, dtype=str, skipinitialspace=True, comment="#")
    df.columns = [c.strip() for c in df.columns]
    missing = [c for c in REQUIRED_COLUMNS if c not in df.columns]
    if missing:
        raise PortfolioError(f"필수 컬럼이 없습니다: {', '.join(missing)} (필요: {', '.join(REQUIRED_COLUMNS)})")

    df = df.dropna(how="all")
    for col in (GROUP_COLUMN, KIND_COLUMN, SOURCE_COLUMN):
        if col not in df.columns:
            df[col] = ""
        df[col] = df[col].fillna("").str.strip()
    bad_kind = sorted(set(df[KIND_COLUMN]) - {"", CASH_LIKE})
    if bad_kind:
        raise PortfolioError(f"{KIND_COLUMN} 컬럼에는 '{CASH_LIKE}' 또는 빈칸만 쓸 수 있습니다: {', '.join(bad_kind)}")
    df["종목코드"] = df["종목코드"].str.strip().str.upper()
    df["종목명"] = df["종목명"].str.strip()
    if df["종목코드"].isna().any() or (df["종목코드"] == "").any():
        raise PortfolioError("종목코드가 비어 있는 행이 있습니다.")
    dup = df[df["종목코드"].duplicated()]["종목코드"].tolist()
    if dup:
        raise PortfolioError(f"중복된 종목코드가 있습니다: {', '.join(dup)}")

    # 예수금 행: 목표비중이 비어 있으면 0, 행이 없으면 0원으로 추가
    is_cash = df["종목코드"] == CASH_CODE
    df.loc[is_cash, "목표비중"] = df.loc[is_cash, "목표비중"].fillna("0")
    df.loc[is_cash, "종목명"] = df.loc[is_cash, "종목명"].fillna(CASH_NAME)
    df.loc[is_cash, GROUP_COLUMN] = ""        # 예수금은 묶음에 넣지 않음
    df.loc[is_cash, KIND_COLUMN] = ""
    if not is_cash.any():
        df = pd.concat([df, pd.DataFrame([{"종목코드": CASH_CODE, "종목명": CASH_NAME, "목표비중": "0", "보유수량": "0",
                                            GROUP_COLUMN: "", KIND_COLUMN: ""}])],
                       ignore_index=True)

    df["목표비중"] = [_to_number(v, "목표비중", n) for v, n in zip(df["목표비중"], df["종목명"])]
    df["보유수량"] = [_to_number(v, "보유수량", n) for v, n in zip(df["보유수량"], df["종목명"])]

    for text, n in zip(df[SOURCE_COLUMN], df["종목명"]):
        if text:
            _parse_source(text, n)
    total = df["목표비중"].sum()
    if not has_linked(df) and abs(total - 100) > WEIGHT_TOLERANCE:   # 연동 목표는 resolve_linked_targets 에서 확인
        raise PortfolioError(f"목표비중의 합이 100%가 아닙니다 (현재 {total:.2f}%).")
    if (df["보유수량"] < 0).any() or (df["목표비중"] < 0).any():
        raise PortfolioError("목표비중과 보유수량은 음수일 수 없습니다.")
    if (df.loc[is_cash, "목표비중"] != 0).any():
        raise PortfolioError("예수금 목표비중은 0으로 적으세요 (비중은 예수금을 뺀 종목 평가액 기준).")
    cl = df[KIND_COLUMN] == CASH_LIKE
    if (df.loc[cl, "목표비중"] != 0).any():
        names = ", ".join(df.loc[cl & (df["목표비중"] != 0), "종목명"])
        raise PortfolioError(f"{CASH_LIKE} 종목은 목표비중을 0으로 적으세요: {names}")
    df.loc[cl, GROUP_COLUMN] = ""
    if use_cash_for_rebalance is None:
        use_cash_for_rebalance = registry_item_for(path).get("use_cash_for_rebalance", False)
    df.attrs["use_cash_for_rebalance"] = use_cash_for_rebalance
    return df.reset_index(drop=True)


def stock_codes(df: pd.DataFrame) -> list[str]:
    """시세를 조회할 종목코드 (예수금 제외, 현금성 포함)"""
    return [c for c in df["종목코드"] if c != CASH_CODE]


def is_cash_like(df: pd.DataFrame) -> pd.Series:
    return df[KIND_COLUMN] == CASH_LIKE


# ──────────────────────────────────────────────────────────────
# 목표비중 연동 (다른 포트폴리오의 실제비중)
# ──────────────────────────────────────────────────────────────
def _parse_source(text: str, row_name: str = "") -> tuple[str, list[str]]:
    pid, sep, codes = str(text).partition(":")
    codes = [c.strip().upper() for c in codes.split("+") if c.strip()]
    if not sep or not pid.strip() or not codes:
        raise PortfolioError(f"[{row_name}] {SOURCE_COLUMN} 형식은 '포트폴리오id:종목코드+종목코드' 입니다: {text}")
    return pid.strip(), codes


def has_linked(df: pd.DataFrame) -> bool:
    return SOURCE_COLUMN in df.columns and (df[SOURCE_COLUMN] != "").any()


def _source_frames(df: pd.DataFrame) -> dict[str, dict]:
    """목표출처에 나온 포트폴리오들 {id: {"name", "df"}}"""
    if not has_linked(df):
        return {}
    reg = {p["id"]: p for p in load_registry()}
    out = {}
    for text in df.loc[df[SOURCE_COLUMN] != "", SOURCE_COLUMN]:
        pid, _ = _parse_source(text)
        if pid in out:
            continue
        if pid not in reg:
            raise PortfolioError(f"{SOURCE_COLUMN}: portfolios.json 에 없는 포트폴리오 id 입니다: {pid}")
        src = load_portfolio(reg[pid]["csv"])
        if has_linked(src):
            raise PortfolioError(f"{SOURCE_COLUMN}: 연동 원본({reg[pid]['name']})도 다른 포트폴리오에 연동돼 있습니다.")
        out[pid] = {"name": reg[pid]["name"], "df": src}
    return out


def price_codes(df: pd.DataFrame) -> list[str]:
    """시세를 조회할 종목코드 (이 포트폴리오 + 목표출처 원본 포트폴리오)"""
    codes = stock_codes(df)
    for src in _source_frames(df).values():
        codes += stock_codes(src["df"])
    return list(dict.fromkeys(codes))


def resolve_linked_targets(df: pd.DataFrame, prices: dict[str, float]) -> pd.DataFrame:
    """목표출처가 있는 행의 목표비중을 원본 포트폴리오의 현재 실제비중(합)으로 바꾼다."""
    sources = _source_frames(df)
    if not sources:
        return df
    actual = {}
    for pid, src in sources.items():
        calc, _ = compute(src["df"], prices)
        actual[pid] = dict(zip(calc["종목코드"], calc["실제비중"].fillna(0)))
    df = df.copy()
    links = []
    for i, text in df[SOURCE_COLUMN].items():
        if not text:
            continue
        pid, codes = _parse_source(text, df.at[i, "종목명"])
        missing = [c for c in codes if c not in actual[pid]]
        if missing:
            raise PortfolioError(f"[{df.at[i, '종목명']}] {sources[pid]['name']}에 없는 종목코드: {', '.join(missing)}")
        df.at[i, "목표비중"] = float(sum(actual[pid][c] for c in codes))
        src_names = dict(zip(sources[pid]["df"]["종목코드"], sources[pid]["df"]["종목명"]))
        links.append({"code": df.at[i, "종목코드"], "name": df.at[i, "종목명"], "group": df.at[i, GROUP_COLUMN] or None,
                      "from": [src_names[c] for c in codes]})
    total = df["목표비중"].sum()
    if abs(total - 100) > 0.05:
        raise PortfolioError(f"연동한 목표비중의 합이 100%가 아닙니다 (현재 {total:.2f}%). {SOURCE_COLUMN}를 확인하세요.")
    df.attrs["linked"] = {"from": " · ".join(s["name"] for s in sources.values()), "items": links}
    return df


def _fmt_qty(v: float) -> str:
    return str(int(v)) if float(v).is_integer() else repr(float(v))


def save_holdings(path: Path, qty: dict[str, float] | None = None, cash: float | None = None) -> None:
    """화면에서 수정한 보유수량/예수금을 CSV에 저장 (다른 컬럼·주석·순서는 그대로 유지)."""
    qty = {str(k).strip().upper(): float(v) for k, v in (qty or {}).items()}
    for code, v in [*qty.items(), *([(CASH_CODE, cash)] if cash is not None else [])]:
        if v is None or math.isnan(v) or v < 0:
            raise PortfolioError(f"{code}: 0 이상의 숫자를 입력하세요.")

    with _CSV_LOCK:
        raw = path.read_text(encoding="utf-8")
        bom = "\ufeff" if raw.startswith("\ufeff") else ""
        rows = list(csv.reader(io.StringIO(raw.lstrip("\ufeff"))))
        hi = next(i for i, r in enumerate(rows) if r and not r[0].lstrip().startswith("#"))   # 위쪽 주석 건너뜀
        header = [h.strip() for h in rows[hi]]
        ci, ni, ti, qi = (header.index(c) for c in REQUIRED_COLUMNS)
        found = set()
        for row in rows[hi + 1:]:
            if not row or row[0].lstrip().startswith("#") or len(row) <= max(ci, qi):
                continue
            code = row[ci].strip().upper()
            if code in qty:
                row[qi] = _fmt_qty(qty[code])
                found.add(code)
            elif code == CASH_CODE and cash is not None:
                row[qi] = _fmt_qty(cash)
                found.add(CASH_CODE)
        missing = set(qty) - found
        if missing:
            raise PortfolioError(f"CSV에 없는 종목코드입니다: {', '.join(sorted(missing))}")
        if cash is not None and CASH_CODE not in found:
            new = [""] * len(header)
            new[ci], new[ni], new[ti], new[qi] = CASH_CODE, CASH_NAME, "0", _fmt_qty(cash)
            rows.append(new)

        buf = io.StringIO()
        csv.writer(buf, lineterminator="\n").writerows(rows)
        tmp = path.with_suffix(path.suffix + ".tmp")
        tmp.write_text(bom + buf.getvalue(), encoding="utf-8")
        os.replace(tmp, path)   # 원자적 교체: 읽는 쪽이 반쯤 쓴 파일을 보지 않도록


# ──────────────────────────────────────────────────────────────
# 현재가 조회 (kis_utils)
# ──────────────────────────────────────────────────────────────
class _AdaptiveLimiter:
    """스레드 공용 요청 간격 제한기 (거절 시 간격 x1.5, 성공 시 x0.95)"""

    def __init__(self):
        self.interval = START_INTERVAL
        self.lock = threading.Lock()
        self.next_at = 0.0

    def wait(self):
        with self.lock:
            now = time.monotonic()
            slot = max(now, self.next_at)
            self.next_at = slot + self.interval
        if slot > now:
            time.sleep(slot - now)

    def rejected(self):
        with self.lock:
            self.interval = min(MAX_INTERVAL, self.interval * 1.5)
            self.next_at = max(self.next_at, time.monotonic() + self.interval)

    def accepted(self):
        with self.lock:
            self.interval = max(MIN_INTERVAL, self.interval * 0.95)


_LIMITER = _AdaptiveLimiter()   # 학습된 간격을 조회 주기 간에 유지


def previous_close(quote, price: float) -> float | None:
    """KIS의 전일 종가, 또는 현재가에서 부호를 적용한 전일 대비를 뺀 값."""
    try:
        close = float(quote.get("stck_prdy_clpr"))
        if math.isfinite(close) and close > 0:
            return close
    except (TypeError, ValueError):
        pass
    try:
        change = float(quote.get("prdy_vrss"))
    except (TypeError, ValueError):
        return None
    sign = str(quote.get("prdy_vrss_sign", "")).strip()
    if sign in {"1", "2"}:
        change = abs(change)
    elif sign in {"4", "5"}:
        change = -abs(change)
    elif change != 0:
        return None
    close = price - change
    return close if math.isfinite(close) and close > 0 else None


def _fetch_one(code: str) -> tuple[str, float | None, float | None, str | None]:
    import kis_utils

    msg = ""
    for _ in range(MAX_RETRY):
        _LIMITER.wait()
        try:
            df = kis_utils.price(code)
            quote = df.iloc[0] if not df.empty else {}
            value = float(quote.get("stck_prpr", 0))
            if not math.isfinite(value) or value <= 0:
                raise ValueError("현재가 없음")
            _LIMITER.accepted()
            return code, value, previous_close(quote, value), None
        except Exception as e:  # noqa: BLE001
            msg = str(e)
            if "EGW00201" in msg:   # 초당 거래건수 초과 → 간격 늘리고 재시도
                _LIMITER.rejected()
                continue
            break
    return code, None, None, _friendly(msg)


def iter_quotes(codes: list[str]):
    """(종목코드, 현재가, 전일종가, 오류메시지) 를 수신 순서대로 내보낸다."""
    import kis_utils

    kis_utils._get_access_token()  # 토큰 갱신이 필요하면 스레드 시작 전에 한 번만
    with ThreadPoolExecutor(max_workers=MAX_WORKERS) as pool:
        for fut in as_completed([pool.submit(_fetch_one, c) for c in codes]):
            yield fut.result()


def fetch_quotes(codes: list[str], progress: bool = True) -> tuple[dict[str, float], dict[str, float]]:
    prices, previous_closes, failed = {}, {}, {}
    for i, (code, value, close, err) in enumerate(iter_quotes(codes), 1):
        if err:
            failed[code] = err
        else:
            prices[code] = value
            if close is not None:
                previous_closes[code] = close
        if progress:
            print(f"\r  현재가 조회 {i}/{len(codes)}", end="", file=sys.stderr, flush=True)
    if progress:
        print(file=sys.stderr)

    if failed:
        lines = "\n".join(f"  - {c}: {m}" for c, m in failed.items())
        raise PortfolioError(f"현재가를 가져오지 못한 종목이 있습니다.\n{lines}")
    return prices, previous_closes


def _friendly(msg: str) -> str:
    if "EGW00201" in msg:
        return "조회 요청이 너무 많습니다. 잠시 후 다시 시도하세요."
    if "EGW00123" in msg or "EGW00121" in msg or "token" in msg.lower():
        return "접근 토큰이 만료되었거나 유효하지 않습니다. `kis token`으로 재발급하세요."
    if "appkey" in msg.lower() or "EGW00103" in msg or "EGW00105" in msg:
        return "앱키/앱시크릿이 유효하지 않습니다. .env 설정을 확인하세요."
    if "현재가 없음" in msg or "없는" in msg:
        return "종목코드를 확인하세요 (시세 정보 없음)."
    return "현재가 조회에 실패했습니다. 종목코드와 네트워크 상태를 확인하세요."


# ──────────────────────────────────────────────────────────────
# 계산
# ──────────────────────────────────────────────────────────────
LEAD_ALLOCATED_GROUPS = {"금", "국내주식"}


def compute(df: pd.DataFrame, prices: dict[str, float]) -> tuple[pd.DataFrame, float]:
    df = df.copy()
    df["현재가"] = df["종목코드"].map({**prices, CASH_CODE: 1.0})
    df["평가액"] = df["보유수량"] * df["현재가"]
    total = float(df["평가액"].sum())                       # 총평가액 (예수금 · 현금성 포함)
    invested = (df["종목코드"] != CASH_CODE) & ~is_cash_like(df)
    base = float(df.loc[invested, "평가액"].sum())
    cash = float(df.loc[df["종목코드"] == CASH_CODE, "평가액"].sum())
    use_cash = df.attrs.get("use_cash_for_rebalance", False)
    trade_base = base + cash if use_cash else base
    if trade_base <= 0:
        raise PortfolioError("리밸런싱할 종목 평가액 또는 예수금이 없습니다.")

    target = df["목표비중"] / 100
    current = df["평가액"].where(invested, 0.0)
    actual = current / base if base > 0 else current * 0
    df["실제비중"] = (actual * 100).where(invested)
    # 허용 오차 내에서 목표비중 합이 100%가 아니어도 예수금을 초과하지 않게 배분.
    per_weight = trade_base / target[invested].sum() if use_cash else base
    if use_cash:
        target_value = target * per_weight
        amount = (target_value - current).where(invested)
        dev = -amount / target_value.where(target_value > 0) * 100
    else:
        amount = ((target - actual) * base).where(invested)
        dev = (actual - target) / target.where(target > 0) * 100
    eff = target.copy()   # 표시할 목표비중
    trade_dev = dev.copy()  # 매매 신호의 기준 (대표 배분 묶음의 표시 이격률과는 별도)
    grouped = df[invested & (df[GROUP_COLUMN] != "")]
    for group, idx in grouped.groupby(GROUP_COLUMN).groups.items():
        t_sum, a_sum = target[idx].sum(), actual[idx].sum()
        group_target = t_sum * per_weight
        group_amount = group_target - current[idx].sum()
        if use_cash:
            group_dev = -group_amount / group_target * 100 if group_target > 0 else math.nan
        else:
            group_dev = (a_sum - t_sum) / t_sum * 100 if t_sum > 0 else math.nan
        if group in LEAD_ALLOCATED_GROUPS:
            # 동률이면 입력 순서상 첫 종목을 대표로 사용한다 (브라우저와 동일).
            lead = current[idx].idxmax()
            eff[idx] = actual[idx]
            eff.at[lead] = t_sum - (a_sum - actual.at[lead])
            dev[idx] = 0.0
            lead_target = eff.at[lead]
            dev.at[lead] = (actual.at[lead] - lead_target) / lead_target * 100 if lead_target > 0 else math.nan
            amount[idx] = 0.0
            amount.at[lead] = group_amount
            trade_dev[idx] = 0.0
            trade_dev.at[lead] = group_dev
        else:
            amount[idx] = group_amount
            dev[idx] = trade_dev[idx] = group_dev
            eff[idx] = (t_sum - (a_sum - actual[idx])).clip(lower=0)
    df["매매기준이격률"] = trade_dev.where(invested)
    df["표시목표"] = eff * 100
    df["이격률"] = dev.where(invested)
    df["매매금액"] = amount
    df["매매수량"] = df["매매금액"] / df["현재가"]
    return df, total


def rebalance_summary(calc: pd.DataFrame, threshold: float) -> dict:
    """리밸런싱이 필요한 종목 수 (묶음은 한 번만 셈) → 포트폴리오 탭 표시용"""
    st = calc[(calc["종목코드"] != CASH_CODE) & ~is_cash_like(calc)]
    seen, out = set(), {"buy": 0, "sell": 0}
    for g, d, a in zip(st[GROUP_COLUMN], st["매매기준이격률"], st["실제비중"]):
        if g and g not in LEAD_ALLOCATED_GROUPS:
            if g in seen:
                continue
            seen.add(g)
        s = signal(d, a, threshold)
        if s in out:
            out[s] += 1
    return out


def signal(dev: float, actual: float, threshold: float) -> str:
    """이격률 = (실제 - 목표) / 목표 → 기준보다 많이 보유하면 매도, 적게 보유하면 매수"""
    if math.isnan(dev):                      # 목표 0: 보유 중이면 전량 매도
        return "sell" if actual > 0 else "hold"
    if dev > threshold:
        return "sell"
    if dev < -threshold:
        return "buy"
    return "hold"


# ──────────────────────────────────────────────────────────────
# 출력
# ──────────────────────────────────────────────────────────────
def _num(v):
    return None if v is None or (isinstance(v, float) and math.isnan(v)) else round(float(v), 6)


def build_payload(df: pd.DataFrame, total: float, threshold: float, source: str,
                  name: str = DEFAULT_NAME, pid: str | None = None, portfolios: list[dict] | None = None,
                  *, previous_closes: dict[str, float] | None = None) -> dict:
    rows, cash_like = [], []
    previous_closes = previous_closes or {}
    cash = {"amount": 0.0, "target": 0.0}
    for r in df.itertuples(index=False):
        if r.종목코드 == CASH_CODE:
            cash = {"name": r.종목명, "amount": _num(r.보유수량), "target": _num(r.목표비중)}
            continue
        if r.구분 == CASH_LIKE:       # 현금성: 표 아래 예수금 옆에 따로 표시
            cash_like.append({"code": r.종목코드, "name": r.종목명, "qty": _num(r.보유수량),
                              "price": _num(r.현재가), "previousClose": _num(previous_closes.get(r.종목코드)),
                              "value": _num(r.평가액)})
            continue
        rows.append({
            "code": r.종목코드,
            "name": r.종목명,
            "target": _num(r.표시목표 if r.묶음 in LEAD_ALLOCATED_GROUPS else r.목표비중),
            **({"configuredTarget": float(r.목표비중),
                "needsSplitTrade": bool(-r.매매금액 > r.평가액 + 1e-6)} if r.묶음 in LEAD_ALLOCATED_GROUPS else {}),
            "group": r.묶음 or None,
            "actual": _num(r.실제비중),
            "dev": _num(r.이격률),
            "tradeQty": _num(r.매매수량),
            "tradeAmt": _num(r.매매금액),
            "qty": float(r.보유수량) if r.묶음 in LEAD_ALLOCATED_GROUPS else _num(r.보유수량),
            "price": float(r.현재가) if r.묶음 in LEAD_ALLOCATED_GROUPS else _num(r.현재가),
            "previousClose": _num(previous_closes.get(r.종목코드)),
            "value": _num(r.평가액),
            "signal": signal(r.매매기준이격률, r.실제비중, threshold),
        })
    return {
        "useCashForRebalance": df.attrs.get("use_cash_for_rebalance", False),
        "linked": df.attrs.get("linked"),     # 목표비중 연동 정보 (없으면 None)
        "id": pid,
        "portfolios": portfolios or [],      # 다른 포트폴리오로 가는 탭 (GitHub Pages)
        "name": name,
        "asOf": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "source": source,
        "threshold": threshold,
        "total": total,
        "cash": cash,
        "cashLike": cash_like,
        "rows": rows,
    }


def _js(v) -> str:
    return json.dumps(v, ensure_ascii=False).replace("</", "<\\/")


def template_key() -> str:
    """화면 템플릿 버전 (내용 해시) → Pages 에서 열려 있는 페이지가 새 템플릿 배포를 알아채고 새로고침"""
    return hashlib.sha256(TEMPLATE.read_bytes()).hexdigest()[:12]


def render_page(payload: dict | None, mode: str = "file", history: dict | None = None) -> str:
    """mode: "file"(HTML 파일) · "live"(portfolio_live.py) · "pages"(GitHub Pages)
    history: pf_history.build_index 결과 (포트폴리오 지수 차트)"""
    return (TEMPLATE.read_text(encoding="utf-8")
            .replace("/*__DATA__*/null", _js(payload))
            .replace("/*__HISTORY__*/null", _js(history))
            .replace('/*__MODE__*/"file"', json.dumps(mode)))


def render_html(payload: dict, out: Path, history: dict | None = None) -> None:
    out.write_text(render_page(payload, history=history), encoding="utf-8")


def print_table(df: pd.DataFrame, total: float, threshold: float) -> None:
    cash = df[df["종목코드"] == CASH_CODE].iloc[0]
    cl = df[is_cash_like(df)]
    view = df[(df["종목코드"] != CASH_CODE) & ~is_cash_like(df)].sort_values("이격률", ascending=False, na_position="first")
    extra = f" · {CASH_LIKE} {cl['평가액'].sum():,.0f}원" if len(cl) else ""
    base = view["평가액"].sum()
    print(f"\n총 평가액 {total:,.0f}원 (예수금 {cash['평가액']:,.0f}원{extra} 포함) · 비중 기준 종목 평가액 {base:,.0f}원"
          f" · 기준 이격률 ±{threshold:g}%\n")
    header = f"{'':2}{'목표':>7}{'실제':>8}{'이격률':>9}{'매매수량':>10}{'매매금액':>13}  {'현재가':>10}{'평가액':>13}  종목명"
    print(header)
    for r in view.itertuples(index=False):
        mark = {"buy": "▲", "sell": "▼"}.get(signal(r.매매기준이격률, r.실제비중, threshold), " ")
        dev = ("산정 불가" if r.표시목표 < 0 else "목표0") if math.isnan(r.이격률) else f"{r.이격률:+.2f}%"
        qty = "분할 필요" if r.묶음 in LEAD_ALLOCATED_GROUPS and -r.매매금액 > r.평가액 + 1e-6 else f"{r.매매수량:.2f}"
        grp = f"  [{r.묶음} 묶음]" if r.묶음 else ""
        print(f"{mark:2}{r.표시목표:>6.2f}%{r.실제비중:>7.2f}%{dev:>9}{qty:>10}"
              f"{r.매매금액:>13,.0f}  {r.현재가:>10,.0f}{r.평가액:>13,.0f}  {r.종목명}{grp}")
    for r in cl.itertuples(index=False):
        print(f"{'':2}{'':>7}{'':>8}{'':>9}{'':>10}{'':>13}  {r.현재가:>10,.0f}{r.평가액:>13,.0f}  {r.종목명}  [{CASH_LIKE}]")
    print(f"{'':2}{'':>7}{'':>8}{'':>9}{'':>10}{'':>13}  {'':>10}{cash['평가액']:>13,.0f}  {cash['종목명']}")


def main(argv=None) -> int:
    p = argparse.ArgumentParser(description="포트폴리오 리밸런싱 차트 생성")
    p.add_argument("csv", nargs="?", default=None, help="포트폴리오 CSV (기본: portfolios.json 첫 번째)")
    p.add_argument("-o", "--out", default=None, help="출력 HTML (기본: CSV와 같은 이름.html)")
    p.add_argument("--threshold", type=float, default=DEFAULT_THRESHOLD,
                   help=f"매수/매도 표시 기준 이격률 %% (기본 {DEFAULT_THRESHOLD:g})")
    p.add_argument("--name", default=None, help="포트폴리오 이름 (기본: portfolios.json 의 이름)")
    args = p.parse_args(argv)

    csv_path = Path(args.csv) if args.csv else default_csv()
    name = args.name or name_for(csv_path)
    out = Path(args.out) if args.out else csv_path.with_suffix(".html")
    try:
        df = load_portfolio(csv_path)
        prices, previous_closes = fetch_quotes(price_codes(df))
        df = resolve_linked_targets(df, prices)
        df, total = compute(df, prices)
    except PortfolioError as e:
        print(f"오류: {e}", file=sys.stderr)
        return 1

    print_table(df, total, args.threshold)
    import pf_history
    hist = pf_history.build_index(df, pf_history.load_closes(stock_codes(df)))
    payload = build_payload(df, total, args.threshold, csv_path.name, name, previous_closes=previous_closes)
    payload["histKey"] = pf_history.history_key(hist)
    render_html(payload, out, hist)
    print(f"\n리포트 저장: {out.resolve()}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
