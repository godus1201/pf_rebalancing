# 포트폴리오 리밸런싱 (미래에셋 · 키움증권 연금저축(조) · 키움증권 연금저축(박) · 한국투자 IRP · 한국투자 CMA · 나무증권 IRP · 삼성증권 ISA · 신한투자 CMA · 하나증권 ISA · KB증권 CMA)

한국투자증권 API(`kis_utils`)로 현재가를 받아 목표 비중 대비 실제 비중 · 이격률 · 매매수량 · 매매금액을 계산하고 차트로 보여 줍니다.

- 이격률 < −15% → 빨강 (매수: 목표보다 적게 보유), 이격률 > +15% → 파랑 (매도: 목표보다 많이 보유) — 기준은 `portfolio.py`의 `DEFAULT_THRESHOLD`
- 페이지 위쪽 포트폴리오 탭에 리밸런싱이 필요한 포트폴리오를 ▲매수 · ▼매도 종목 수로 표시
- 정렬: 이격률(높은순 ↔ 낮은순, 기본 높은순), 종목명(ㄱ→ㅎ)
- 여러 포트폴리오: 페이지 위쪽 탭으로 이동
- 모바일: 화면을 좌우로 넘기면 다음·이전 포트폴리오로 이동 (끝에서는 반대쪽 끝으로 순환, 표의 가로 스크롤 · 수량 입력 중에는 제외). 키보드 ← → 도 같은 동작. 전환은 페이지를 새로 불러오지 않고 왼/오른쪽 슬라이드 애니메이션으로 바뀝니다
- 합계 행은 화면에 표시된 목표·실제 비중 열의 합입니다. 묶음 종목은 "이 종목 단독으로 맞출 때"의 목표로 표시되어, 묶음의 실제비중과 목표합이 다르면 목표 합계가 100%와 달라질 수 있습니다
- 포트폴리오 지수 차트: 목표비중대로 만든 가상 포트폴리오의 추이 (기간 1개월~전체, 기본 1년)
- 실제 비중은 **예수금(· 현금성)을 뺀 종목 평가액 합** 기준. 총평가액 = 종목 평가액 합 + 현금성 + 예수금.
- 등록된 모든 포트폴리오는 종목 평가액에 예수금을 더해 매매 목표금액과 이격률을 계산하며, 순매수 금액 합계는 예수금입니다. 현금성 상품은 계속 제외합니다. `portfolios.json`에서 `use_cash_for_rebalance: false`로 지정하면 이전 방식(종목 평가액만 기준)으로 계산합니다.

## 계산식

| 항목 | 식 |
|---|---|
| 평가액 | 보유수량 × 현재가 |
| 실제 비중 | 평가액 ÷ 종목 평가액 합 (예수금 · 현금성 제외) |
| 이격률 | (현재 평가액 − 목표금액) ÷ 목표금액 |
| 매매금액 | 목표금액(목표비중 × 매매 기준 평가액) − 현재 평가액 |
| 매매수량 | 매매금액 ÷ 현재가 |

**묶음** (예: 키움증권 연금저축의 `금` = ACE KRX금현물 + SOL 국제금, 합계 목표 22.66%)
- 묶음 종목들의 목표비중은 합계만 의미가 있습니다 (CSV의 각 목표비중을 더한 값이 묶음 목표).
- 이격률 · 매매금액은 묶음 합계(실제 합 vs 목표 합)로 계산하고, 매매는 묶음 안 어느 종목으로 해도 됩니다.
- 각 행의 목표 비중 = 묶음 목표 − 나머지 종목의 실제 비중, 매매수량 = 그 종목으로만 맞출 때의 수량.

## 포트폴리오 지수 (`pf_history.py`)

- 지수(t) = 지수(t−1) × (1 + Σ 목표비중 × 종목 일간수익률), 즉 **목표비중대로 매일 리밸런싱**한 가상 포트폴리오. 선택한 기간의 시작 = 100.
- 일별 종가는 FinanceDataReader(`fdr price <코드>`)로 상장일부터 받고, `.cache/history`에 저장해 하루 한 번만 새로 받습니다. 오늘 값은 현재가로 계산합니다.
- 아직 상장 전인 종목이 있는 구간은 상장된 종목 비중을 늘려 계산하고 화면에 회색으로 표시합니다. 상장된 종목 비중이 50% 미만인 구간은 그리지 않습니다.
- 분배금은 반영하지 않은 종가 기준입니다.

## 포트폴리오 수정: `portfolios/*.csv`

| 포트폴리오 | 파일 | 페이지 |
|---|---|---|
| 미래에셋 | `portfolios/mirae.csv` | `.../pf_rebalancing/mirae/` |
| 키움증권 연금저축(조) | `portfolios/kiwoom-pension-cho.csv` | `.../pf_rebalancing/kiwoom-pension-cho/` |
| 키움증권 연금저축(박) | `portfolios/kiwoom-pension-park.csv` | `.../pf_rebalancing/kiwoom-pension-park/` |
| 한국투자 IRP | `portfolios/kis-irp.csv` | `.../pf_rebalancing/kis-irp/` |
| 한국투자 CMA | `portfolios/kis-cma.csv` | `.../pf_rebalancing/kis-cma/` |
| 나무증권 IRP | `portfolios/namu-irp.csv` | `.../pf_rebalancing/namu-irp/` |
| 삼성증권 ISA | `portfolios/samsung-isa.csv` | `.../pf_rebalancing/samsung-isa/` |
| 신한투자 CMA | `portfolios/shinhan-cma.csv` | `.../pf_rebalancing/shinhan-cma/` |
| 하나증권 ISA | `portfolios/hana-isa.csv` | `.../pf_rebalancing/hana-isa/` |
| KB증권 CMA | `portfolios/kb-cma.csv` | `.../pf_rebalancing/kb-cma/` |

```csv
종목코드,종목명,목표비중,보유수량,묶음
411060,ACE KRX금현물,20.40,273,금
...
0066W0,SOL 국제금,2.26,70,금
CASH,예수금,0,23526,
```

- 종목 추가는 한 줄 추가. 종목 목표비중 합계는 반드시 100 (예수금 목표비중은 0).
- `CASH` 행은 예수금 (보유수량 = 금액(원)). `묶음` · `구분` 컬럼은 없어도 됩니다.
- `구분`에 `현금성`이라고 적은 종목(예: 키움증권 연금저축(박)의 1Q 머니마켓액티브)은 리밸런싱 대상이 아닌 보유 상품입니다.
  목표비중 0으로 적고, 현재가로 평가해 총평가액에 넣습니다. 예수금처럼 비중 계산에서는 빠지고, 상세 표에서 예수금 위에 따로 보입니다(수량 수정 가능).
- GitHub에서 이 파일을 수정해 커밋하면 페이지가 바로 다시 만들어집니다.
- **포트폴리오 추가**: CSV를 `portfolios/`에 만들고 `portfolios.json`에 `{"id", "name", "csv"}` 한 줄 추가 (id는 영문·숫자·-·_, 페이지 주소가 됨).
- `목표출처` 컬럼: 목표비중을 다른 포트폴리오의 **실제비중**에 연동합니다. 예: `shinhan-cma:449170+157450` = 신한투자 CMA의 두 종목 실제비중 합.
  하나증권 ISA가 이 방식이라 신한투자 CMA 시세 · 수량이 바뀌면 목표비중도 함께 바뀝니다 (연동 목표 합계도 100%여야 함).
- 주소(id)를 바꿀 때는 예전 id를 `"aliases"`에 적어 두면 예전 주소로 들어와도 새 주소로 이동합니다.

## GitHub에서 실행 (GitHub Actions + Pages)

`.github/workflows/pages.yml` 이 평일 장중(09:00–15:55 KST) 5분마다 시세를 받아 페이지를 배포합니다.
열려 있는 페이지는 1분마다 새 데이터를 확인해 바뀌면 화면을 갱신하고, 화면(템플릿)이 바뀌어 배포되면 페이지를 자동으로 새로고침합니다 (화면 수정값은 유지).

처음 한 번 설정:

1. **Settings → Secrets and variables → Actions → New repository secret**
   - `KIS_APP_KEY_VTS` : 한국투자증권 **모의투자** 앱키
   - `KIS_APP_SECRET_VTS` : 모의투자 앱시크릿
   (시세 조회만 하므로 계좌번호는 필요 없습니다)
2. **Settings → Pages → Build and deployment → Source: GitHub Actions**
3. **Actions → 포트폴리오 페이지 갱신 → Run workflow** 로 첫 실행

페이지 주소: `https://<사용자>.github.io/pf_rebalancing/` (첫 번째 포트폴리오로 이동, 위쪽 탭으로 전환)

참고
- GitHub 예약 실행은 붐빌 때 수 분 늦어질 수 있습니다.
- 공개 저장소에서 60일 동안 커밋이 없으면 GitHub가 예약 실행을 자동으로 멈춥니다 (Actions 탭에서 다시 켜기).
- Pages 화면에서 보유수량 · 예수금을 고치면 **그 브라우저에만** 저장됩니다. 모두에게 반영하려면 `portfolios/`의 CSV를 수정하세요.

## 내 컴퓨터에서 실행

```bash
pip install -r requirements.txt          # .env 에 KIS_ENVIRONMENT="모의투자", KIS_APP_KEY_VTS / KIS_APP_SECRET_VTS 설정
python portfolio_live.py                 # http://localhost:8765/ 실시간 갱신 + 화면 수정 시 CSV 저장 (첫 번째 포트폴리오)
python portfolio_live.py portfolios/kiwoom-pension-cho.csv --port 8767
python portfolio.py portfolios/kiwoom-pension-cho.csv   # 한 번 조회해서 portfolios/kiwoom-pension-cho.html 생성
python build_site.py                     # GitHub Pages와 같은 사이트를 _site/ 에 생성
```
