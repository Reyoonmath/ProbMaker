"""Read school sheets for linguistic evidence, without persisting question bodies."""

from __future__ import annotations

import re
from collections import Counter
from hashlib import sha256
from io import BytesIO

from .intake import APPENDIX, FORM, NUMBER, SHARED, source_rows_hwpx
from .wording import CONDITION, MATH, QUESTION, topic_of

FORM_NAME = r"선택형|객관식|선다형|단답형|서답형|서술형|논술형"
EXTRA_NUMBER = re.compile(
    rf"^\s*(?:[\[【(]\s*({FORM_NAME})\s*[-·]?\s*(\d+)\s*번?\s*[\]】)]|"
    rf"({FORM_NAME})\s*[-·]?\s*(\d+)\s*번?(?=[\s.:)]|$)|[\[【]\s*(\d+)\s*번?\s*[\]】])\s*[.):]?\s*"
)
SECTION = re.compile(rf"^[\[【(]?\s*({FORM_NAME})\s*(?:문항|문제)?\s*[\]】)]?$")
APPENDIX_TITLE = re.compile(
    r"[\[【(]?\s*(?:정답\s*(?:및|과|/)\s*(?:풀이|해설)|답안지|모범\s*답안지|정답지|해설집|문항별\s*해설|정답\s*및\s*채점\s*기준)\s*[\]】)]?"
)
APPENDIX_TAG = re.compile(
    r"[\[【]\s*(?:빠른\s*정답|정답\s*(?:및|과)\s*(?:풀이|해설)|정답표|해설지)\s*[\]】]"
)
INLINE_KEY = re.compile(
    r"(?:[\[【(]\s*(?:정답|해설|풀이|채점\s*기준|모범\s*답안|답)\s*[\]】)]|"
    r"(?<![가-힣])(?:정답|해설|풀이|모범\s*답안|채점\s*기준|답)\s*[:：]|"
    r"^(?:정답|해설|풀이|채점\s*기준|모범\s*답안)\s*(?:$|(?=[①-⑳\d]))|"
    r"(?<![가-힣])(?:이\s*문제의\s*)?정답은\s)"
)
OPTIONS = re.compile(
    r"[①-⑳❶-❿](?![에을를와과로의는])|(?:^|\s)[ㄱㄴㄷㄹㅁ]\s*[.)](?=\s|$)|^\s*\([ㄱㄴㄷㄹㅁ]\)(?=\s|$)"
)
BOX = re.compile(r"[<〈\[【]\s*보\s*기\s*[>〉\]】]")
SCORE = re.compile(r"[\[【(]\s*(?:배점\s*[:：]?\s*)?\d+(?:\.\d+)?\s*점\s*[\]】)]")
ADMIN = re.compile(
    r"수험\s*번호\s*[:：]|수험\s*번호를\s*(?:기재|작성|마킹)|답안지에\s*(?:기재|마킹)|감독관의\s*지시|유의\s*사항|선택형\s*\d+\s*문항|무단\s*전재|성명\s*[:：]"
)
PROOF = re.compile(r"^(?:따라서|그러므로|풀이과정|정답은|해설은|즉,|해설\s*[:：]|채점)")
WORKED_BOX = re.compile(r"(?:증명하는|증명한|보이는|구하는|구한|풀이하는|확인하는|해결하는|계산하는|계산한)\s*과정")
COMMAND = r"(?:[가-힣]+시오|하여라|하라|하세요|써라|골라라|보여라|내어라|내라|고르세요|그려라)"
ASK = re.compile(
    rf"(?:{COMMAND}|"
    r"인가|인가는|얼마인가|무엇인가|(?:것|값|개수|좌표|넓이|길이|확률|합|범위|방정식|최솟값|최댓값)[은는])$"
)
TRANSITION = re.compile(
    r"(?:일\s*때|할\s*때|(?<=\s)때|인\s*경우|이면|이라면|에\s*대하여|에\s*대해)(?=\s|[,，])\s*[,，]?\s*"
)
RELATIVE = re.compile(r"만족시키는|만족하는")
COND_END = re.compile(
    r"때|인\s*경우|에\s*대하|에\s*대해|만족|라\s*하자|라\s*한다|이[다고]|[한된]다|만난다|있다|이고|이며|이면|인 |에서"
)


def item_form(label, options=False):
    if label in ("선택형", "객관식", "선다형"):
        return "선택형"
    if label:
        return "서답형"
    return "선택형" if options else "미지정"


def questions(rows):
    """Keep paragraph boundaries until question, options, inline key and shared stem are resolved."""
    parts, shared = [], []
    shared_range = None
    form = number = ""
    mode = "body"
    options = worked = False
    box_paragraph = None
    seen_numbers = set()
    start = 0
    for raw, loc, _ in rows:
        raw = SCORE.sub("", raw.replace("[그림]", "")).strip()
        if not raw:
            continue
        appendix = APPENDIX_TAG.search(raw)
        if appendix:
            before = raw[: appendix.start()].strip()
            if number and is_question(before):
                parts.append(before)
            break
        if APPENDIX_TITLE.fullmatch(raw) or (
            APPENDIX.fullmatch(raw) and raw.strip() not in ("정답", "[정답]", "【정답】", "(정답)")
        ):
            break
        section = SECTION.fullmatch(raw) or FORM.fullmatch(raw)
        header = SHARED.match(raw)
        extra = EXTRA_NUMBER.match(raw)
        marked = NUMBER.match(raw) if not extra else None
        if section or header or marked or extra:
            if marked or extra:
                label = (extra[1] or extra[3]) if extra else marked[1]
                ref = (extra[2] or extra[4] or extra[5]) if extra else marked[2]
                if mode == "key" and (label or form, ref) in seen_numbers:
                    break
            # Material before the first problem number is the exam cover, not a missed question.
            if parts and number:
                yield (number, item_form(form, options), parts)
            parts, options, worked, box_paragraph = [], False, False, None
            mode = "body"
            start = loc["paragraph"]
            if section:
                form, number, shared_range, shared = section[1], "", None, []
                continue
            if header:
                shared_range = (int(header[1]), int(header[2]))
                shared, number, mode = [header[3]], "", "shared"
                continue
            form = label or form
            seen_numbers.add((form, ref))
            number = (f"{form} " if form else "") + ref
            if shared_range and shared_range[0] <= int(ref) <= shared_range[1]:
                parts.extend(shared)
            else:
                shared_range, shared = None, []
            raw = raw[(extra or marked).end() :].strip()
        if mode == "key":
            continue
        key = INLINE_KEY.search(raw)
        if key:
            raw, mode = raw[: key.start()].strip(), "key"
        if not raw or ADMIN.search(raw):
            continue
        if mode == "shared":
            shared.append(raw)
            continue
        paragraph = (loc["section"], loc["paragraph"]) if "cell" in loc else None
        if worked and paragraph:
            # Fill-in proofs often have circled equation labels and their own mathematical prose.
            # Read the actual request outside this table, not the steps given inside it.
            continue
        if worked and not paragraph:
            worked = False
        # A question may refer to <보기> in its text. Only the actual 보기 block is skipped.
        cut = BOX.search(raw)
        if cut:
            prefix, following = raw[: cut.start()].strip(), raw[cut.end() :].lstrip()
            if following.startswith(("에서", "중", "에", "의", "와", "를", "는", "가", "로")) or (
                prefix and not prefix.endswith((".", "?", "。", "？"))
            ):
                cut = None
        choice = OPTIONS.search(raw)
        circled = bool(choice and re.search("[①-⑳❶-❿]", choice[0]))
        if circled:
            prefix = raw[:choice.start()].strip()
            # Numbered blanks in a request and labels beside a displayed equation are not choices.
            blank = "빈칸" in prefix and not is_question(prefix) and is_question(raw)
            equation_label = MATH.search(prefix) and not MATH.sub("", prefix).strip(" ,.:…") and not raw[choice.end():].strip()
            if blank or equation_label:
                choice, circled = None, False
        if circled:
            options = True
        if mode == "choices":
            continue
        if mode == "box":
            if circled:
                mode = "choices"
            if (
                key
                or cut
                or choice
                or (paragraph and paragraph == box_paragraph)
                or not is_question(raw)
            ):
                continue
            mode = "body"
        if cut or choice:
            boundary = min(m.start() for m in (cut, choice) if m)
            raw = raw[:boundary].strip()
            if not key:
                mode = "choices" if circled else "box"
                box_paragraph = paragraph
        if raw:
            if not parts:
                start = loc["paragraph"]
            parts.append(raw)
            worked = bool(WORKED_BOX.search(raw))
    if parts:
        yield (number or f"문단 {start}", item_form(form, options), parts)


def is_question(text):
    line = text.strip()
    return bool(line.endswith(("?", "？")) or ASK.search(line.rstrip(".。!！ ").strip()))


def clauses(parts, form="미지정"):
    # Protect punctuation inside equations and decimal numbers during sentence segmentation.
    joined = " ".join(p + "." if re.search(COMMAND + r"\s*$", p) else p for p in parts)
    held = []

    def stash(m):
        held.append(m[0])
        return f"«{len(held) - 1}»"

    protected = re.sub(r"\$[^$]*\$|\d+\.\d+", stash, joined)

    def restore(s):
        return re.sub(r"«(\d+)»", lambda m: held[int(m[1])], s.strip())

    proviso = re.compile(r"[\(（]\s*단(?:\s*[,，]\s*|\s+)([^()（）]+)[)）]")
    conditions = ["단, " + restore(m[1]).rstrip(".。 ") for m in proviso.finditer(protected)]
    protected = proviso.sub("", protected)
    aid = re.compile(r"[\(（]\s*([^()（）]+?(?:이용|사용|참고|활용)하시오)[.。]?\s*[)）]")
    conditions.extend(restore(m[1]) for m in aid.finditer(protected))
    protected = aid.sub("", protected)
    protected = re.sub(rf"({COMMAND})(?=\s+[\(（][가나다라마])", r"\1.", protected)
    sentences = [restore(s) for s in re.findall(r"[^.!?。！？]+[.!?。！？]*", protected) if s.strip()]
    last = next(
        (
            i
            for i in reversed(range(len(sentences)))
            if is_question(sentences[i])
            or (form == "선택형" and re.search(r"\$[^$]*\$[은는]\s*$", sentences[i]))
        ),
        None,
    )
    if last is None:
        return []
    result = [
        (CONDITION, s)
        for s in sentences[:last]
        if not is_question(s) and COND_END.search(s) and not PROOF.match(s) and not WORKED_BOX.search(s)
    ]
    result.extend((CONDITION, s) for s in conditions if s)
    for later in sentences[last + 1 :]:
        if re.match(r"^[\(（][가나다라마][)）]", later):
            result.extend(
                (CONDITION, s.strip())
                for s in re.split(r"[\(（][가나다라마][)）]", later)
                if COND_END.search(s) and not is_question(s)
            )
    final = sentences[last]
    if ADMIN.search(final):
        return []
    final = re.sub(r"^(?:따라서|그러므로)\s*[,，]?\s*", "", final)
    matches = list(TRANSITION.finditer(final)) or list(RELATIVE.finditer(final))
    if matches and final[matches[-1].end() :].strip(" ,"):
        end = matches[-1].end()
        result.append((CONDITION, final[:end].strip()))
        final = final[end:].lstrip(" ,")
    result.append((QUESTION, final))
    return result


# Only math terminology, particles and exam syntax survive. Unknown vocabulary and
# numerical, symbolic or narrative particulars become slots, including names in Korean.
NOUNS = """이차함수 일차함수 삼차함수 사차함수 합성함수 역함수 다항함수 지수함수 로그함수 삼각함수
함수 방정식 이차방정식 일차방정식 연립방정식 부등식 이차부등식 연립부등식 그래프 곡선 직선 반직선
포물선 대칭축 최고차항 계수 상수항 다항식 항등식 인수 실근 허근 중근 근 영점 해 해집합 실수 자연수
유리수 무리수 정수 양수 음수 홀수 짝수 상수 변수 원점 꼭짓점 교점 접점 좌표 축 좌표평면 절편
구간 정의역 치역 공역 최솟값 최댓값 극댓값 극솟값 값 합 차 곱 개수 범위 순서 경우 수 조건
높이 길이 넓이 부피 거리 둘레 점 선 선분 평면 도형 삼각형 사각형 원 원주 반지름 지름 각 변
수열 항 일반항 첫째항 공차 공비 점화식 급수 극한 극한값 미분계수 도함수 적분 정적분 부정적분
접선 기울기 미분가능 연속 확률 통계 기댓값 평균 분산 표준편차 순열 조합 사건 표본 집합 원소
부분집합 명제 진리집합 벡터 성분 내적 행렬 원의 방정식 풀이 과정 이유 관계 식 좌변 우변
보기 다음 것 중 공통부분 최단거리 대각선 교선 판별식 증가 감소 양의 음의 단위 개 전체 전체집합 방향
확률변수 정규분포 표준정규분포 표준정규분포표 표본평균 모평균 모분산 모표준편차 신뢰구간 신뢰도 모집단
표본분산 시행 독립시행 이항분포 중복조합 중복순열 순서쌍 공집합 합집합 교집합 부분집합 여집합 필요조건
충분조건 필요충분조건 대우 유리함수 무리함수 상수함수 항등함수 합성함수 연속함수 증가함수 감소함수
열린구간 닫힌구간 반닫힌구간 점근선 극값 수선 발 위치 속도 가속도 크기 중점 칸 빈칸 명제 진리집합
이유 설명 답 방법 조합 양변 공통근 부호 차수 일대일대응 일대일함수 그림 표 상황 사이 위 아래 안
부정 역 참 거짓 등호 무리식 유리식 겉넓이 인원수 점수 초점 장축 단축 중심 문장 이름
일차식 이차식 복소수 켤레복소수 실수부분 허수부분 허수단위 나머지 몫 인수정리 나머지정리 조립제법 인수분해
일차항 이차항 전개식 연립이차방정식 연립일차부등식 지수 로그 상용로그 상용로그표 진수 밑 지수법칙
거듭제곱 거듭제곱근 지수방정식 로그방정식 지수부등식 로그부등식 일반각 동경 호도법 주기 사분면
행렬식 성분 행 열 거듭제곱근표 관계식 풀이과정""".split()  # noqa: SIM905
PARTICLES = (
    "으로부터",
    "으로서",
    "에서는",
    "에서의",
    "에서만",
    "만으로",
    "만의",
    "만이",
    "만을",
    "만은",
    "중의",
    "로의",
    "으로",
    "에서",
    "에게",
    "까지",
    "부터",
    "마다",
    "이라면",
    "이면",
    "이고",
    "이며",
    "일",
    "이다",
    "이다면",
    "이라고",
    "라고",
    "이라",
    "라",
    "인",
    "인지를",
    "에는",
    "들의",
    "들을",
    "들이",
    "인",
    "은",
    "는",
    "을",
    "를",
    "의",
    "에",
    "와",
    "과",
    "이",
    "가",
    "로",
    "도",
    "만",
)
GRAMMATICAL_WORDS = """서로 다른 모두 모든 각각 같은 작은 큰 것부터 순서대로 정확히 가능한 다음 중 옳은 옳지 않은
있는 대로 고른 고르면 나열한 구하시오 구하여라 구하라 구하세요 구해 구하여 보시오 무엇인가 얼마인가
인가 몇 몇 개인가 만족하는 만족시키는 만족하도록 하는 한다 하자 대하여 대해 때 경우 이때 주어진
만나는 만나고 만난다 이루는 지나는 지나고 갖는 구할 고르시오 골라라 서술하시오 서술하여라 서술하라
증명하시오 증명하여라 증명하라 쓰시오 써라 나타내시오 나타내어라 나타내라 설명하시오 설명하여라 설명하라
보이시오 있다 없다 이다 이고 이며 라 할 때라 하였을 때의 되도록 되는 되는지 되어 이하 이상 미만 초과
가운데 크기 차례 가장 나눈 나머지 일 때 까지 관계없이 반드시 아닌 아니다 양인 음인 구한 구하면
참인 거짓인 오직 적어도 많아야 고르세요 단 및 또는 혹은 참 거짓 항상 동시에 임의의 임의로
서로소인 알맞은 올바른 잘못된 바르게 짝지은 순서쌍으로 차례로 크기가 만큼 같은 같을 같다 다를
다르다 이용하여 이용한 이용한 후 이기 위한 어느 어떤 모든 구하고 구하는 구해라 구했을 나올
성립하는 성립할 성립하도록 성립한다 만족시킨다 만족한다 만족시킬 만족할 만족하도록 하도록
만나도록 만날 만나지 지나도록 지날 갖도록 갖는다 가질 가진다 가지는 이루도록 이루는
미분가능한 연속인 정의된 정의한 구한다 취하는 따르는 따른다 임의추출하여 뽑을 놓을 될
되어야 하고 하면 한다고 라고 이를 다음과 그 보기에서 위의 아래의 바로 그중
옳지 틀린 참일 거짓일 답하시오 적으시오 그리시오 밝히시오 찾으시오 가능한지 각각의
나타낸 나타내는 차례대로 써넣으시오 먼저 반드시 기호로 이유를 보다 어떠한 말하시오 제시하시오 판별하시오
판별하여라 판별하라 판단하시오 바꾸시오 계산하면 계산하시오 간단히 각각의 구분하시오 서술하고 무슨 아닌지
인수분해하시오 인수분해하여라 인수분해하면 인수분해한 인수분해되는 인수분해되도록 하시오 푸시오 풀어라
논술하시오 표현하시오 이용하시오 사용하시오 참고하시오 이용한 나누었을 나눌 나누어떨어지고 나누어떨어진다
채우고 채우시오 고쳐 표시하시오 경우를 밑이 최대가 최소가"""
GRAMMAR = frozenset(GRAMMATICAL_WORDS.split())
COUNT_WORDS = {
    "한",
    "두",
    "세",
    "네",
    "다섯",
    "여섯",
    "일곱",
    "여덟",
    "아홉",
    "열",
    "첫째",
    "둘째",
    "셋째",
    "넷째",
}
VOCAB = re.compile(
    "(?:"
    + "|".join(sorted(set(NOUNS), key=len, reverse=True))
    + ")(?:"
    + "|".join(sorted(set(PARTICLES), key=len, reverse=True))
    + ")?$"
)


def template(text, *, mark_unknown=False):
    value = BOX.sub("〈보기〉", MATH.sub("□", text))
    value = re.sub(r"\([가나다라마ㄱㄴㄷㄹㅁ]\)", "(□)", value)
    value = re.sub(r"\d+(?:\.\d+)?", "□", value)
    value = re.sub(r"[^가-힣□〈〉\s,.?]+", "□", value)

    def word(m):
        w = m[0]
        if w in COUNT_WORDS:
            return "□"
        if w in GRAMMAR or w in PARTICLES or VOCAB.fullmatch(w):
            return w
        suffix = next((p for p in PARTICLES if w.endswith(p) and len(w) > len(p)), "")
        return ("◇" if mark_unknown else "□") + suffix

    value = re.sub(r"[가-힣]+", word, value)
    value = re.sub(r"□(?:[\s,]*□)+", "□", value)
    value = re.sub(r"□\s+(?=의\b|[이가는은를을]\b|[이인일](?:다|고|며|\s*때))", "□", value)
    value = " ".join(value.split())
    # A long context is not a reusable expression. Retain the clause around its predicate.
    if len(value.split()) > 13:
        value = "□ " + " ".join(value.split()[-12:])
    return value if re.search(r"[가-힣]{2}|[은는]\??$|\?$", value) else ""


CONDITION_PHRASES = re.compile(
    r"최고차항의 계수가 (?:□|양수|음수)인 (?:이차|삼차|사차|다항)함수|"
    r"(?:다음|주어진) 조건을 (?:만족시킨다|만족한다|만족시키는|만족하는)|"
    r"(?:모든|임의의) (?:실수|자연수|정수) □에 (?:대하여|대해)|"
    r"서로 다른 □\s*(?:개의?\s*)?(?:실근|근|교점|점)(?:을|를|에서|의)?(?: 갖는| 가진다|에서 만나는)?|"
    r"□축과 만나는 (?:서로 다른 )?□\s*점의 □좌표|"
    r"(?:직선 |곡선 )?□의 대칭축이 (?:직선 )?□일 때|"
    r"□(?:와|과) □는 서로소인 자연수|□를 만족시키는 (?:실수|자연수|정수|함수)|"
    r"(?:다항식 )?□[을를] □[으]?로 나누었을 때의 나머지(?:가|는)?|"
    r"(?:이차방정식|방정식) □의 (?:서로 다른 )?□ 근을 □(?:라|이라) (?:하자|할 때)"
)
QUESTION_PHRASES = re.compile(
    r"(?:〈보기〉에서 )?옳은 것만을 있는 대로 고른 것은\?|"
    r"(?:□의 )?(?:최솟값|최댓값|값|개수|좌표|범위|넓이|길이|합|곱|확률|방정식|극한값|나머지|경우의 수)"
    r"(?:은|는|[을를] (?:구하시오|구하여라|구하라|구하면))[\s.?!]*$|"
    r"(?:□[을를] )?인수분해\s*(?:하시오|하여라|하면\?)[.?!]*$|"
    r"(?:풀이\s*과정|그 과정|이유)[을를] (?:서술하시오|쓰시오|설명하시오)[.!]*$"
)


def expressions(value, role):
    marked = template(value, mark_unknown=True)
    if not marked:
        return []
    # A context full of names or narrative details gives a poor phrase with many blanks.
    # Prefer the intact mathematical collocation or request that actually occurs in it.
    slots = re.sub(r"[□◇](?:[\s,]*[□◇])+", "□", marked.replace("◇", "□"))
    found = [
        m[0].strip()
        for m in (CONDITION_PHRASES if role == CONDITION else QUESTION_PHRASES).finditer(marked)
    ]
    if marked.count("◇") <= 1:
        found.insert(0, slots)
    elif not found:
        # Preserve an intelligible tail across unfamiliar topics, without saving the story.
        tail = marked.rsplit("◇", 1)[-1].lstrip()
        if len(tail.split()) >= 2 and re.search(r"[가-힣]{2,}", tail):
            found.append("□" + ("" if tail.split()[0] in PARTICLES else " ") + tail)
        elif role == QUESTION:
            ending = re.search(rf"(?:{COMMAND}[.!]?|[은는]?\?)$", marked)
            if ending:
                found.append("□" + ("" if "?" in ending[0] else " ") + ending[0])
    return list(dict.fromkeys(found))


def extract(data: bytes) -> dict:
    rows, _ = source_rows_hwpx(BytesIO(data), mark_equations=True)
    counts = Counter()
    examples = {}
    identity = sha256()
    accepted = missed = 0
    for ref, form, parts in questions(rows):
        pieces = clauses(parts, form)
        if not pieces:
            missed += 1
            continue
        topic = topic_of(" ".join(value for _, value in pieces))
        if form == "미지정" and not pieces[-1][1].endswith(("?", "？")):
            form = "서답형"
        # Hash the unmasked, pre-choice body in memory; the cache only receives the digest and phrases.
        identity.update(("\x1e" + re.sub(r"\s+", "", " ".join(parts))).encode())
        has_question = False
        for role, value in pieces:
            for frame in expressions(value, role):
                key = (role, form, topic, frame)
                counts[key] += 1
                examples.setdefault(key, ref)
                has_question |= role == QUESTION
        accepted += int(has_question)
        missed += int(not has_question)
    return {
        "identity": identity.hexdigest(),
        "questions": accepted,
        "missed": missed,
        "phrases": [[*key, count, examples[key]] for key, count in sorted(counts.items())],
    }
