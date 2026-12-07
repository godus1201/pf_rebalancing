"""
포트폴리오 실시간 리포트 서버

kis_utils로 현재가를 주기적으로 조회하고, 값이 바뀔 때마다 브라우저 화면을 즉시 갱신한다.
(Server-Sent Events 사용 · 새로고침 불필요)
화면에서 보유수량 · 예수금을 수정하면 portfolio.csv에 저장되고 바로 재계산된다.

    .venv/bin/python portfolio_live.py                    # http://localhost:8765/ (portfolios.json 첫 번째)
    .venv/bin/python portfolio_live.py portfolios/kiwoom-pension-cho.csv --port 8767
    .venv/bin/python portfolio_live.py --interval 3
    .venv/bin/python portfolio_live.py my.csv --port 9000

- 매 주기마다 CSV를 다시 읽으므로 종목 추가 · 수량 변경도 서버 재시작 없이 반영된다.
- 서버는 리포트 화면 · 이벤트 스트림 · 보유수량 저장 API만 제공한다 (프로젝트 파일은 노출하지 않음).
- 기본은 127.0.0.1 에만 열린다. 원격에서는 SSH 터널(ssh -L 8765:localhost:8765 ...)로 접속.
"""
from __future__ import annotations

import argparse
import json
import sys
import threading
import time
from datetime import datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlsplit

import pf_history
import portfolio as pf


def _signature(payload: dict) -> str:
    """시각(asOf)을 뺀 내용 — 이것이 바뀌었을 때만 화면 갱신"""
    return json.dumps({k: v for k, v in payload.items() if k != "asOf"}, sort_keys=True, ensure_ascii=False)


class Hub:
    """포트폴리오 · 현재가 · 최신 화면 데이터를 보관하고, 바뀌면 연결된 브라우저를 깨운다."""

    def __init__(self, csv_path: Path, threshold: float, static_out: Path | None, name: str = pf.DEFAULT_NAME):
        self.csv_path, self.threshold, self.static_out, self.name = csv_path, threshold, static_out, name
        self.cond = threading.Condition()
        self.df = None                       # 최근에 읽은 CSV
        self.prices: dict[str, float] = {}   # 최근에 받은 현재가 (조회 실패 시 직전 값 유지)
        self.previous_closes: dict[str, float] = {}
        self.payload: dict | None = None
        self.data_ver = 0
        self.status: dict = {"ok": False, "offline": True, "error": "첫 시세 조회 중…"}
        self.status_ver = 0
        self._last_sig = None
        self.history: dict | None = None       # 포트폴리오 지수 (하루 한 번 갱신)
        self._hist_for = None                  # (날짜, 목표비중) — 바뀌면 다시 계산

    # 상태 메시지
    def set_status(self, status: dict):
        with self.cond:
            self.status = status
            self.status_ver += 1
            self.cond.notify_all()

    # CSV 다시 읽기 (실패하면 PortfolioError)
    def reload(self):
        df = pf.load_portfolio(self.csv_path)
        with self.cond:
            self.df = df
        return df

    def update_price(self, code: str, value: float, close: float | None):
        with self.cond:
            self.prices[code] = value
            if close is None:
                self.previous_closes.pop(code, None)
            else:
                self.previous_closes[code] = close
        self.recompute()

    # 현재 df + prices 로 재계산, 바뀌었으면 전송
    def recompute(self) -> bool:
        with self.cond:
            df, prices, previous_closes = self.df, dict(self.prices), dict(self.previous_closes)
        if df is None or not all(c in prices for c in pf.price_codes(df)):
            return False   # 아직 한 번도 시세를 못 받은 종목이 있으면 보류
        try:
            df = pf.resolve_linked_targets(df, prices)   # 목표비중 연동 (다른 포트폴리오 실제비중)
            calc, total = pf.compute(df, prices)
        except pf.PortfolioError as e:
            self.set_status({"ok": False, "error": f"계산 오류 · {e}"})
            return False
        payload = pf.build_payload(calc, total, self.threshold, self.csv_path.name, self.name,
                                   previous_closes=previous_closes)
        payload["histKey"] = pf_history.history_key(self.history)
        sig = _signature(payload)
        with self.cond:
            if sig == self._last_sig:
                return False
            self._last_sig = sig
            self.payload = payload
            self.data_ver += 1
            self.cond.notify_all()
        if self.static_out:
            pf.render_html(payload, self.static_out, self.history)
        return True

    def refresh_history(self, df):
        """하루 한 번 또는 목표비중이 바뀌면 지수 다시 계산 (실패해도 리포트는 계속)"""
        if pf.has_linked(df):
            with self.cond:
                prices = dict(self.prices)
            if not all(c in prices for c in pf.price_codes(df)):
                return   # 연동 목표를 계산할 시세가 아직 없음 → 다음 주기에
            try:
                df = pf.resolve_linked_targets(df, prices)
            except pf.PortfolioError:
                return
        now = datetime.now()
        key = (now.date(), now.strftime("%H:%M") >= pf_history.REFETCH_AFTER,
               tuple(zip(df["종목코드"], df["목표비중"].round(1))))
        if key == self._hist_for:
            return
        try:
            hist = pf_history.build_index(df, pf_history.load_closes(pf.stock_codes(df), log=lambda m: print(m, flush=True)))
        except Exception as e:  # noqa: BLE001
            print(f"[{datetime.now():%H:%M:%S}] 지수 계산 실패: {e!r}", file=sys.stderr, flush=True)
            return
        with self.cond:
            self.history, self._hist_for = hist, key
        self.recompute()


def poll_loop(hub: Hub, interval: float):
    """종목을 돌아가며 조회하고, 현재가가 하나 들어올 때마다 재계산해서 바뀌었으면 즉시 전송"""
    while True:
        started = time.monotonic()
        try:
            df = hub.reload()   # 매 주기 다시 읽음 → CSV 수정 즉시 반영
        except pf.PortfolioError as e:
            now = datetime.now().strftime("%H:%M:%S")
            print(f"[{now}] CSV 오류: {e}", file=sys.stderr, flush=True)
            hub.set_status({"ok": False, "error": f"{now} CSV 오류 · {e}"})
            time.sleep(interval)
            continue

        hub.refresh_history(df)
        hub.recompute()   # CSV만 바뀐 경우(수량·예수금 직접 수정)도 반영
        names = dict(zip(df["종목코드"], df["종목명"]))
        failed: dict[str, str] = {}
        try:
            for code, value, close, err in pf.iter_quotes(pf.price_codes(df)):
                if err:
                    failed[code] = err
                else:
                    hub.update_price(code, value, close)
        except Exception as e:  # noqa: BLE001 — 네트워크 등 예기치 못한 오류에도 루프 유지
            print(f"[{datetime.now():%H:%M:%S}] 예외: {e!r}", file=sys.stderr, flush=True)
            failed["*"] = "시세 조회 중 오류"

        now = datetime.now().strftime("%H:%M:%S")
        took = time.monotonic() - started
        if failed:
            first = next(iter(failed))
            msg = (f"{now} 일부 조회 실패 ({len(failed)}종목, 예: {names.get(first, first)} · {failed[first]})"
                   f" · 직전 시세 유지, 재시도 중")
            print(f"[{now}] {msg}", file=sys.stderr, flush=True)
            hub.set_status({"ok": False, "error": msg})
        else:
            hub.set_status({"ok": True, "checkedAt": now, "interval": interval, "cycle": round(took, 1)})
        time.sleep(max(0.0, interval - took))


def make_handler(hub: Hub):
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):  # 요청 로그 숨김
            pass

        def do_GET(self):
            path = self.path.split("?", 1)[0]
            if path in ("/", "/index.html", "/portfolio.html"):
                return self._page()
            if path == "/events":
                return self._events()
            if path == "/history.json":
                with hub.cond:
                    hist = hub.history
                return self._json(200, hist)
            self.send_error(404)

        def do_POST(self):
            if self.path.split("?", 1)[0] != "/api/holdings":
                return self.send_error(404)
            # 다른 웹사이트가 이 서버로 몰래 저장 요청을 보내지 못하도록:
            # JSON 요청만 받고(브라우저가 사전 확인 요청을 보내게 됨), 출처가 이 서버인지 확인
            origin = self.headers.get("Origin")
            if origin and urlsplit(origin).netloc != self.headers.get("Host"):
                return self._json(403, {"ok": False, "error": "허용되지 않은 출처입니다."})
            if "application/json" not in (self.headers.get("Content-Type") or ""):
                return self._json(415, {"ok": False, "error": "JSON 요청만 받습니다."})
            try:
                length = int(self.headers.get("Content-Length") or 0)
                body = json.loads(self.rfile.read(min(length, 1_000_000)) or b"{}")
                qty = {str(k): float(v) for k, v in (body.get("qty") or {}).items()}
                cash = None if body.get("cash") is None else float(body["cash"])
                pf.save_holdings(hub.csv_path, qty=qty, cash=cash)
                hub.reload()
                hub.recompute()
            except pf.PortfolioError as e:
                return self._json(400, {"ok": False, "error": str(e)})
            except (ValueError, TypeError, AttributeError):
                return self._json(400, {"ok": False, "error": "숫자를 확인하세요."})
            print(f"[{datetime.now():%H:%M:%S}] 저장 · 보유수량 {qty or '-'} · 예수금 {cash if cash is not None else '-'}",
                  flush=True)
            return self._json(200, {"ok": True, "savedAt": datetime.now().strftime("%H:%M:%S")})

        def _json(self, code: int, data: dict):
            body = json.dumps(data, ensure_ascii=False).encode("utf-8")
            self.send_response(code)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def _page(self):
            with hub.cond:
                payload = hub.payload
            body = pf.render_page(payload, mode="live", history=hub.history).encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Cache-Control", "no-store")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def _send(self, event: str, data: dict):
            msg = f"event: {event}\ndata: {json.dumps(data, ensure_ascii=False)}\n\n"
            self.wfile.write(msg.encode("utf-8"))
            self.wfile.flush()

        def _events(self):
            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream; charset=utf-8")
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Accel-Buffering", "no")
            self.end_headers()
            seen_data, seen_status = -1, -1
            try:
                while True:
                    with hub.cond:
                        hub.cond.wait_for(
                            lambda: hub.data_ver != seen_data or hub.status_ver != seen_status, timeout=15)
                        payload, dv = hub.payload, hub.data_ver
                        status, sv = hub.status, hub.status_ver
                    sent = False
                    if dv != seen_data and payload is not None:
                        self._send("data", payload)
                        sent = True
                    seen_data = dv
                    if sv != seen_status:
                        self._send("status", status)
                        seen_status = sv
                        sent = True
                    if not sent:  # 15초간 변화 없음 → 연결 유지용 주석
                        self.wfile.write(b": ping\n\n")
                        self.wfile.flush()
            except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError):
                pass  # 브라우저 탭 닫힘

    return Handler


def main(argv=None) -> int:
    p = argparse.ArgumentParser(description="포트폴리오 실시간 리포트 서버")
    p.add_argument("csv", nargs="?", default=None, help="포트폴리오 CSV (기본: portfolios.json 첫 번째)")
    p.add_argument("--interval", type=float, default=5.0,
                   help="한 바퀴(전 종목) 최소 조회 주기(초, 기본 5) · 종목이 많으면 KIS 호출 한도 때문에 더 걸림")
    p.add_argument("--threshold", type=float, default=pf.DEFAULT_THRESHOLD,
                   help=f"매수/매도 표시 기준 이격률 %% (기본 {pf.DEFAULT_THRESHOLD:g})")
    p.add_argument("--name", default=None, help="포트폴리오 이름 (기본: portfolios.json 의 이름)")
    p.add_argument("--host", default="127.0.0.1", help="바인딩 주소 (기본 127.0.0.1)")
    p.add_argument("--port", type=int, default=8765, help="포트 (기본 8765)")
    p.add_argument("--no-static", action="store_true", help="갱신 시 portfolio.html 파일을 덮어쓰지 않음")
    args = p.parse_args(argv)

    csv_path = Path(args.csv) if args.csv else pf.default_csv()
    name = args.name or pf.name_for(csv_path)
    try:
        pf.load_portfolio(csv_path)  # 시작 전에 CSV 형식/목표비중 합계 검증
    except pf.PortfolioError as e:
        print(f"오류: {e}", file=sys.stderr)
        return 1

    hub = Hub(csv_path, args.threshold, None if args.no_static else csv_path.with_suffix(".html"), name)
    threading.Thread(target=poll_loop, args=(hub, args.interval), daemon=True).start()

    server = ThreadingHTTPServer((args.host, args.port), make_handler(hub))
    server.daemon_threads = True
    print(f"실시간 리포트: http://localhost:{args.port}/  ({args.interval:g}초 간격 · Ctrl+C 종료)", flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
