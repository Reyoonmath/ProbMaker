# ProbMaker · 문항제작소

고등학교 수학 문항을 읽고, 변형을 만들고, 도판과 검토된 해설을 편집 가능한 한글 문제지 한 파일로 조립하는 로컬 도구다. 교사, 도판 담당, 해설 집필자, 독자는 같은 프로젝트의 명령을 사용한다. 각 담당자에게 필요한 작업물은 파일로 전달할 수 있다.

## 설치

Python 3.11 이상에서 저장소 루트를 열고 다음 명령을 실행한다. 아래 예시는 Windows PowerShell 기준이다. macOS·Linux에서는 가상환경의 `bin/python`으로 같은 Python 명령을 실행할 수 있다.

```powershell
python -m venv .venv
.\.venv\Scripts\python -m pip install -r requirements.txt
$py = (Resolve-Path .venv\Scripts\python.exe).Path
& $py -m probmaker --help
```

## 한 문항으로 시작하기

다음 예제는 새 연습용 원문을 만들어 숫자변형과 심화변형을 한 개씩 제작한다. `$work`에 처음 쓸 폴더를 지정한다. 학교 자료를 쓸 때는 같은 인자에 자신의 자료 경로를 넣는다.

```powershell
$work = Join-Path (Get-Location) '.work/practice'
$env:PROBMAKER_EXCHANGE = Join-Path $work 'exchange'
$env:PROBMAKER_OUTLINE = (Resolve-Path examples/outline.json).Path
& $py examples/make_demo.py --graph "$work/source.hwpx"
& $py -m probmaker --root "$work" intake --job practice --source "$work/source.hwpx"
& $py -m probmaker --root "$work" screen --job practice --mode both
& $py -m probmaker --root "$work" make --job practice --item 1 --numeric 1 --deep 1
```

`make`가 출력한 경로에서 `의뢰.json`을 찾는다. 도판이 필요한 이 예제는 다음 순서로 진행한다.

| 담당 | 할 일 | 다음 단계로 넘길 자료 |
|---|---|---|
| 도판 담당 | 작도 명세에 따라 PNG를 만들고 열어서 좌표, 비율, 표기, 인쇄 폭을 확인한다. | 검수한 PNG와 그림 의뢰 폴더의 `결과.json` |
| 제작 담당 | `dispatch --job practice`를 다시 실행해 그림을 접수하고 문제와 도판을 전달한다. | 해설 의뢰 경로 |
| 집필자·독자 | 각자 문제를 풀어 집필본과 최초 풀이를 작성한다. 최초 풀이를 접수한 다음 독자가 원문·출제 의도·집필본을 대조한다. | 독자 검토와 문항별 해설이 담긴 `결과.json` |
| 제작 담당 | `receive`로 해설을 접수하고 `compose`로 미주형 HWPX를 만든다. `render`로 한글에서 재열기하고 지면을 검토한 뒤 `publish`로 납품한다. | 학생용 HWPX 한 파일 |

각 담당자가 그대로 실행할 명령과 회신 형식은 역할별 안내에 있다. [도판 작도와 검수](docs/도판.md) · [해설 집필과 독립 검수](docs/해설.md) · [한글 조판과 납품](docs/조판.md)

## 적용 범위

- PDF·HWPX·이미지를 접수한다. 스캔·도판의 기호가 모호하면 사람이 읽은 발문과 원면 위치를 `--reading`으로 등록한다. `screen`은 원문별 풀이와 변형 후보를 비교한다.
- `make`는 등록된 유형이나 채택한 원고에서 변형을 만든다. 다른 유형은 `author`와 `adopt`로 작성·독자 검토를 거쳐 등록한다. 창작 `create`는 대수·미적분Ⅰ·확률과 통계에서 검증된 기출의 풀이 단계와 난도를 대조한다. [출제와 선별 기준](docs/문항_출제_공통기준.md)
- 실제 수업에는 해당 과목의 소단원 ID·명칭·순서를 담은 단원표를 `PROBMAKER_OUTLINE`으로 지정한다. 예제 단원표는 두 연습 과목의 일부 소단원만 담고 있다. 파일 내용이 바뀌면 이전 작업의 판본과 구별한다. `create`에 쓰는 기출 원장과 발문 표현집의 시험지는 사용자가 준비한다. [입력과 작업 폴더](docs/입력과_작업.md)
- `compose`는 Python에서 수식·그림·미주가 있는 HWPX를 만든다. `render`와 `publish`의 최종 지면 검수는 Windows용 한컴 한글과 자동화 파일 접근 모듈을 사용한다. [조판 환경](docs/조판.md)

독립 작업자는 사람이거나 별도의 AI 세션일 수 있다. 지원 유형의 자동 풀이는 집필 초안을 만드는 기능이다. 실제 정답과 풀이를 독자가 확인해 회신해야 납품 단계가 열린다.

```powershell
& $py -m unittest discover -s tests -v
```
