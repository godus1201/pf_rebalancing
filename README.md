# 포트폴리오 리밸런싱 (미래에셋)

한국투자증권 API(`kis_utils`)로 현재가를 받아 목표 비중 대비 실제 비중 · 이격률 · 매매수량 · 매매금액을 계산하고 차트로 보여 줍니다.

- 이격률 < −20% → 빨강 (매수: 목표보다 적게 보유), 이격률 > +20% → 파랑 (매도: 목표보다 많이 보유)
- 정렬: 이격률(낮은순 ↔ 높은순), 종목명(ㄱ→ㅎ)
- 예수금 포함 계산: 총평가액 = 종목 평가액 합 + 예수금

## 계산식

| 항목 | 식 |
|---|---|
| 평가액 | 보유수량 × 현재가 |
| 실제 비중 | 평가액 ÷ 총평가액 |
| 이격률 | (실제비중 − 목표비중) ÷ 목표비중 |
| 매매금액 | (목표비중 − 실제비중) × 총평가액 |
| 매매수량 | 매매금액 ÷ 현재가 |

## 포트폴리오 수정: `portfolio.csv`

```csv
종목코드,종목명,목표비중,보유수량
365780,ACE 국고채10년,12,43
...
CASH,예수금,0,5000000
```

- 종목 추가는 한 줄 추가. 목표비중 합계(예수금 포함)는 반드시 100.
- `CASH` 행은 예수금 (보유수량 = 금액(원)).
- GitHub에서 이 파일을 수정해 커밋하면 페이지가 바로 다시 만들어집니다.

## GitHub에서 실행 (GitHub Actions + Pages)

`.github/workflows/pages.yml` 이 평일 장중(09:00–15:55 KST) 5분마다 시세를 받아 페이지를 배포합니다.
열려 있는 페이지는 1분마다 새 데이터를 확인해 바뀌면 화면을 갱신합니다.

처음 한 번 설정:

1. **Settings → Secrets and variables → Actions → New repository secret**
   - `KIS_APP_KEY_VTS` : 한국투자증권 **모의투자** 앱키
   - `KIS_APP_SECRET_VTS` : 모의투자 앱시크릿
   (시세 조회만 하므로 계좌번호는 필요 없습니다)
2. **Settings → Pages → Build and deployment → Source: GitHub Actions**
3. **Actions → 포트폴리오 페이지 갱신 → Run workflow** 로 첫 실행

페이지 주소: `https://<사용자>.github.io/pf_rebalancing/`

참고
- GitHub 예약 실행은 붐빌 때 수 분 늦어질 수 있습니다.
- 공개 저장소에서 60일 동안 커밋이 없으면 GitHub가 예약 실행을 자동으로 멈춥니다 (Actions 탭에서 다시 켜기).
- Pages 화면에서 보유수량 · 예수금을 고치면 **그 브라우저에만** 저장됩니다. 모두에게 반영하려면 `portfolio.csv`를 수정하세요.

## 내 컴퓨터에서 실행

```bash
pip install -r requirements.txt          # .env 에 KIS_ENVIRONMENT="모의투자", KIS_APP_KEY_VTS / KIS_APP_SECRET_VTS 설정
python portfolio_live.py                 # http://localhost:8765/ 실시간 갱신 + 화면 수정 시 CSV 저장
python portfolio.py                      # 한 번 조회해서 portfolio.html 생성
```
