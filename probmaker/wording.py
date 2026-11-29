"""Meaning-preserving exam wording. Recognition works from the printed question alone."""

from __future__ import annotations

import re
from dataclasses import dataclass
from functools import cache

CONDITION = "조건 제시"
QUESTION = "마지막 질문"
MATH = re.compile(r"\$[^$]*\$")


@dataclass(frozen=True)
class Wording:
    label: str
    role: str
    forms: tuple[str, ...]


# Each group can exchange its surface forms without changing its mathematical slots.
# The first form is used to recognize an independently printed question. The collection
# can include any generalized exam phrase, including ones outside these exchange groups.
WORDINGS = (
    Wording(
        "값 구하기",
        QUESTION,
        ("구하시오", "구하여라", "구하라", "구하세요", "구해 보시오", "구하여 보시오"),
    ),
    Wording("서술하기", QUESTION, ("서술하시오", "서술하여라", "서술하라")),
    Wording("나타내기", QUESTION, ("나타내시오", "나타내어라", "나타내라")),
    Wording("증명하기", QUESTION, ("증명하시오", "증명하여라", "증명하라")),
    Wording("설명하기", QUESTION, ("설명하시오", "설명하여라", "설명하라")),
    Wording("인수분해", QUESTION, ("인수분해하시오", "인수분해하여라", "인수분해하라")),
    Wording("방정식 풀기", QUESTION, ("푸시오", "풀어라")),
    Wording("선택하기", QUESTION, ("고르시오", "골라라", "고르세요")),
    Wording(
        "값·합·곱의 질문형", QUESTION, ("{amount}을 구하시오.", "{amount}은?", "{amount}을 구하면?")
    ),
    Wording(
        "개수·좌표의 질문형", QUESTION, ("{measure}를 구하시오.", "{measure}는?", "{measure}를 구하면?")
    ),
    Wording("조건 연결", CONDITION, ("일 때,", "인 경우,")),
    Wording("조건 목록 도입", CONDITION, ("다음 조건을", "다음의 조건을")),
    Wording("근의 개수 표현", CONDITION, ("의 {root_count} 근을", "의 {root_count} 개의 근을")),
    Wording("대상 제시", CONDITION, ("에 대하여", "에 대해")),
    Wording("조건 충족", CONDITION, ("만족하는", "만족시키는")),
    Wording("조건 진술", CONDITION, ("만족한다", "만족시킨다")),
    Wording("오름차순", CONDITION, ("작은 것부터", "작은 순서대로")),
    Wording("내림차순", CONDITION, ("큰 것부터", "큰 순서대로")),
    Wording(
        "축과의 교점",
        CONDITION,
        (
            "가 {axis}축과 만나는 {number} 점의",
            "와 {axis}축이 만나는 {number} 점의",
            "와 {axis}축의 {number} 교점의",
        ),
    ),
)


@cache
def form_regex(form: str, compact=False) -> re.Pattern:
    slots = {
        "axis": r"(?P<axis>\$[xy]\$|[xy□])",
        "number": r"(?P<number>(?:서로\s*다른\s*)?(?:한|두|세|네|다섯|여섯|일곱|여덟|아홉|열|□|\d+\s*개의?))",
        "root_count": r"(?P<root_count>(?:서로\s*다른\s*)?(?:한|두|세|네|□))",
        "amount": r"(?P<amount>최솟값|최댓값|극솟값|극댓값|극한값|값|확률|합|곱|몫|방정식)",
        "measure": r"(?P<measure>개수|좌표|넓이|길이|부피|범위|거리|둘레|기울기|나머지|경우의\s*수)",
    }
    parts = []
    for part in re.split(r"(\{\w+\}|\s+)", form):
        if part.startswith("{"):
            parts.append(slots[part[1:-1]])
        elif part.isspace():
            parts.append("" if compact else r"\s*")
        else:
            parts.append(re.escape(part))
    return re.compile("".join(parts) + (r"(?!서)" if form == "에 대해" else ""))


def canonical_wording(compacted: str) -> str:
    for group in WORDINGS:
        canonical = group.forms[0].replace(" ", "")
        for form in group.forms[1:]:
            # Apply register changes only to the command at the end of the question.
            pattern = form_regex(form, compact=True)
            if group.role == QUESTION:
                pattern = re.compile(pattern.pattern + r"(?=[.!?]?$)")
            compacted = pattern.sub(
                lambda m, template=canonical: template.format(**m.groupdict()), compacted
            )
    return compacted


TOPICS = {
    "확률·통계": r"확률|통계|기댓값|표준편차|분산|순열|조합|경우의 수|표본",
    "수열": r"수열|점화식|일반항|공차|공비|급수",
    "미적분": r"미분|도함수|적분|극한|접선|극댓값|극솟값",
    "지수·로그": r"지수함수|지수방정식|지수부등식|지수법칙|로그|거듭제곱근",
    "삼각함수": r"삼각함수|호도법|동경|사인법칙|코사인법칙",
    "다항식·복소수": r"다항식|항등식|인수분해|나머지정리|조립제법|복소수|허수단위",
    "행렬": r"행렬",
    "도형·벡터": r"삼각형|사각형|원뿔|구의 |직육면체|벡터|내적|정사영|타원|쌍곡선",
    "함수·그래프": r"함수|그래프|대칭축|곡선|포물선|교점|좌표",
    "방정식·부등식": r"방정식|부등식|실근|허근|근의|판별식",
    "집합·명제": r"집합|명제|조건의 진리|대우",
}


def topic_of(text: str) -> str:
    return next((topic for topic, pattern in TOPICS.items() if re.search(pattern, text)), "공통")


TARGETS = re.compile(
    r"최솟값|최댓값|극솟값|극댓값|극한값|개수|(?<![가-힣])(?:합|곱|몫)|좌표|넓이|길이|부피|"
    r"확률|실근|범위|거리|둘레|기울기|나머지|경우의\s*수|인수분해|방정식|일반항|값"
)
ACTION = re.compile(r"인수분해|증명|서술|논술|설명|풀이\s*과정|그\s*과정|이유|푸시오|풀어라")
JOINED_TASK = re.compile(r"구하고|그리고|채우고|작성하고|나타내고|증명하고|설명하고|고치고|(?:구한|그린|작성한)\s*후")
POLARITY = re.compile(r"옳지\s*않은|틀린|잘못된|거짓인|아닌\s*것|옳은|올바른|참인")
MULTIPLE = re.compile(r"모두|있는\s*대로|것만을|것을\s*모두")
RESPONSE_END = re.compile(r"[?？]|(?:[가-힣]+시오|[가-힣]+(?:하여라|하라|해라|세요)|써라|골라라|풀어라|나타내어라)[.!。！]?")
CHOICE_MARK = re.compile(r"[①-⑳❶-❿](?![에을를와과로의는])")
BOX_MARK = re.compile(r"(?:<\s*보\s*기\s*>|〈\s*보\s*기\s*〉|\[\s*보\s*기\s*\]|【\s*보\s*기\s*】)(?!\s*(?:에서|중|에|의|와|를|는|가|로))")
POSTSCRIPT = re.compile(
    r"\s*(?:[(（]\s*단\s*[,，\s]|[(（][^()（）\n]*?(?:이용|사용|참고|활용)하시오[.。]?\s*[)）]|"
    r"[\[【(]\s*(?:배점\s*[:：]?\s*)?\d+(?:\.\d+)?\s*점\s*[\]】)])"
)


def response_parts(prompt: str) -> tuple[str, str, str]:
    """Split at actual choices or post-question instructions, keeping the printed suffix intact."""
    masked = MATH.sub(lambda m: "¤" * len(m[0]), prompt)
    ends = list(RESPONSE_END.finditer(masked))
    choice = None
    for marker in CHOICE_MARK.finditer(masked):
        line = masked[masked.rfind("\n", 0, marker.start()) + 1:marker.start()].strip()
        if "빈칸" in line and not RESPONSE_END.search(line[line.rfind("빈칸"):]):
            continue
        if re.fullmatch(r"[¤\s,.:…]+", line) and not masked[marker.end():].split("\n", 1)[0].strip():
            continue
        if line and not any(end.end() <= marker.start() for end in ends):
            continue
        if not line and re.match(r"\s*[,，]", masked[marker.end():]):
            continue
        choice = marker.start()
        break
    end_at = len(prompt) if choice is None else choice
    form = "선택형" if choice is not None else "서답형"
    before_box, box, after_box = editable_parts(masked[:end_at])
    if box and not after_box and RESPONSE_END.search(before_box):
        end_at = len(before_box)
    for end in reversed(ends):
        if end.end() > end_at:
            continue
        after = masked[end.end():end_at]
        if not after.strip() or POSTSCRIPT.match(after) or BOX_MARK.match(after.lstrip()):
            end_at = end.end()
            break
    return prompt[:end_at], prompt[end_at:], form


def editable_parts(stem: str) -> tuple[str, str, str]:
    """When a 보기 box precedes the request, keep its entries out of the editable prose."""
    marker = BOX_MARK.search(stem)
    if not marker:
        return "", "", stem
    remainder = stem[marker.end():]
    # Only resume on a separate request that clearly refers back to the box.
    following = re.search(r"(?m)^[ \t]*(?=(?:위의?\s*(?:〈보기〉|<보기>|보기)|(?:〈보기〉|<보기>|보기)\s*(?:에서|중)))", remainder)
    pos = marker.end() + following.start() if following else len(stem)
    return stem[:marker.start()], stem[marker.start():pos], stem[pos:]


def final_clause(text: str) -> str:
    prose = MATH.sub("□", text.rstrip(".!?。！？"))
    return re.split(r"(?:때|인\s*경우|이면|이라면)\s*[,，]|[.!?。！？]\s+(?=\S)", prose)[-1]


@cache
def question_targets(text: str) -> frozenset[str]:
    clause = re.sub(r"(?:값|실근|좌표)의\s*(?=합|곱|개수|범위)", "", final_clause(text))
    return frozenset(re.sub(r"\s+", "", s) for s in TARGETS.findall(clause))


@cache
def response_requirements(text: str) -> tuple:
    clause = final_clause(text)
    polarity = POLARITY.search(clause)
    selection = None
    if polarity:
        positive = polarity[0] in ("옳은", "올바른", "참인")
        selection = (positive, bool(MULTIPLE.search(clause, polarity.end())))
    actions = {re.sub(r"\s+", "", s) for s in ACTION.findall(clause)}
    aliases = {"푸시오": "풀기", "풀어라": "풀기", "풀이과정": "과정", "그과정": "과정"}
    return selection, frozenset(aliases.get(a, a) for a in actions)


def apply_forms(prompt: str, choices: dict[str, str]) -> tuple[str, list[str]]:
    # Keep every equation verbatim. Axis tokens are the only equation slots a rule can move.
    held = []
    token = "␞"
    while token in prompt:
        token += "␞"

    def protect(m):
        if m[0] in ("$x$", "$y$"):
            return m[0]
        held.append(m[0])
        return f"{token}{len(held) - 1}{token}"

    stem, rest, _ = response_parts(prompt)
    before_box, box, after_box = editable_parts(stem)
    prefix = MATH.sub(protect, before_box)
    stem = MATH.sub(protect, after_box)
    changed = []
    for group in sorted(WORDINGS, key=lambda g: not any("{" in f for f in g.forms)):
        selected = choices.get(group.label)
        if selected not in group.forms:
            continue
        before = (prefix, stem)
        for form in group.forms:
            if form == selected:
                continue
            pat = form_regex(form)
            if group.role == QUESTION:
                pat = re.compile(pat.pattern + r"(?=[.!?]?\s*$)")
            def replace(match):
                return selected.format(**match.groupdict())
            if group.role == CONDITION:
                prefix = pat.sub(replace, prefix)
            stem = pat.sub(replace, stem)
        if (prefix, stem) != before:
            changed.append(group.label)
    return re.sub(
        re.escape(token) + r"(\d+)" + re.escape(token), lambda m: held[int(m[1])], prefix + box + stem
    ) + rest, changed
