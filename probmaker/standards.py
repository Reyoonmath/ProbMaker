"""Rules applied to newly written problems. Imported school questions keep their original form."""

import re
import unicodedata
from collections import Counter
from fractions import Fraction

from .wording import (
    JOINED_TASK,
    MATH,
    apply_forms,
    editable_parts,
    final_clause,
    response_parts,
)

MARKS = "①②③④⑤"
MARKER = re.compile(r"[①②③④⑤⑥⑦⑧⑨⑩]")
BLANK_OPENING = re.compile(r"다음은[\s\S]+?(?:보이는|구하는)\s*과정이다\.")
FIXED_MULTI = "<보기>에서 옳은 것만을 있는 대로 고른 것은?"
FIGURE_REFERENCE = re.compile(r"그림과\s*같(?:이|은|다|을|으)|그림(?:에서|은\s)|(?:아래|다음|위의)\s*그림|\[그림\]")
FIXED_FORMS = {"값 구하기": "구하시오", "조건 충족": "만족시키는", "조건 진술": "만족시킨다"}


def split_options(prompt):
    _, suffix, form = response_parts(prompt)
    if form != "선택형":
        return prompt.strip(), []
    start = len(prompt) - len(suffix)
    marks = list(MARKER.finditer(suffix))
    if not marks:
        return prompt.strip(), []
    body = prompt[:start + marks[0].start()].strip()
    options = [suffix[m.end():marks[i + 1].start() if i + 1 < len(marks) else None].strip()
               for i, m in enumerate(marks)]
    if "".join(m[0] for m in marks) != MARKS or len(options) != 5 or not all(options):
        raise ValueError("선택형은 ①부터 ⑤까지 다섯 선택지가 순서대로 필요합니다.")
    return body, options


def fixed_forms(form):
    is_choice = form == "선택형"
    return {**FIXED_FORMS, "값·합·곱의 질문형": "{amount}은?" if is_choice else "{amount}을 구하시오.",
            "개수·좌표의 질문형": "{measure}는?" if is_choice else "{measure}를 구하시오."}


def normalize_prompt(prompt):
    stem, _, form = response_parts(prompt)
    forms = fixed_forms(form)
    if JOINED_TASK.search(final_clause(stem)):
        forms.pop("값·합·곱의 질문형")
        forms.pop("개수·좌표의 질문형")
    prompt, _ = apply_forms(prompt, forms)
    stem, tail, _ = response_parts(prompt)
    prefix, box, final = editable_parts(stem)
    def prose(s):
        s = re.sub(r"만족(?:시키)?도록\s*하는", "만족시키는", s)
        s = s.replace("만족하는", "만족시키는").replace("만족한다", "만족시킨다")
        s = re.sub(r"임의의\s+(?:두\s+)?(?=(?:실수|정수|자연수|원소))", "모든 ", s)
        return s.replace("〈보기〉에서 옳은 것만을 있는 대로 고른 것은?", FIXED_MULTI)
    def normalize_part(part):
        return "".join(x if i % 2 else prose(x) for i, x in enumerate(re.split(r"(\$[^$]*\$)", part)))
    return normalize_part(prefix) + box + normalize_part(final) + tail


def scalar_key(token):
    """Signed squared magnitude orders exact rational numbers and simple square roots."""
    s = re.sub(r"[\s$`~]", "", token).replace("−", "-").replace("\\", "")
    s = re.sub(r"frac\{(-?\d+)\}\{(\d+)\}", r"\1/\2", s)
    s = re.sub(r"\{(-?\d+)\}over\{(\d+)\}", r"\1/\2", s)
    rad = re.fullmatch(r"([+-]?(?:\d+(?:/\d+)?)?)(?:sqrt\{(\d+)\}|√(\d+))", s)
    if rad:
        factor = rad[1]
        value = Fraction(factor + "1" if factor in {"", "+", "-"} else factor)
        return value * abs(value) * int(rad[2] or rad[3])
    if re.fullmatch(r"[+-]?\d+(?:/\d+|\.\d+)?", s):
        value = Fraction(s)
        return value * abs(value)
    return None


def option_key(value):
    token = re.sub(r"[\s$`~]", "", str(value))
    pair = re.fullmatch(r"\(([^,]+),([^,]+)\)", token)
    try:
        if pair:
            coordinates = tuple(scalar_key(x) for x in pair.groups())
            return ("pair", *coordinates) if None not in coordinates else None
        scalar = scalar_key(token)
        return ("scalar", scalar) if scalar is not None else None
    except ZeroDivisionError as e:
        raise ValueError("선지 또는 답에 분모가 0인 수가 있습니다.") from e


def numeric_answer(value):
    return re.fullmatch(r"(?:[1-9][0-9]{0,2}|\$[1-9][0-9]{0,2}\$)", str(value).strip()) is not None


def answers_match(left, right):
    """Compare simple scalars exactly, preserving meaningful grouping in other answers."""
    if any(not isinstance(v, str) or not v.strip() for v in (left, right)):
        return False
    def tokens(s):
        return re.sub(r"[\s$`]", "", unicodedata.normalize("NFC", s).replace("−", "-"))
    if tokens(left) == tokens(right):
        return True
    key = option_key(left)
    return key is not None and key == option_key(right)


def proviso_warning(prompt):
    body, _ = split_options(prompt)
    clauses = re.findall(r"\(\s*단\s*,([^)]*)\)", MATH.sub("□", body))
    count = sum(1 + len(re.findall(r"(?:이고|이며|하고)\s*,?\s+", s)) for s in clauses)
    if count >= 3:
        return "단서가 세 개 이상으로 보입니다. 기호 정의와 수학적 조건의 역할을 함께 검토하세요."
    return None


def complexity_warnings(item):
    from .exact import check_model

    steps = item.get("solution", [])
    readings = [("solution_steps", len(steps), 7, "작성 풀이의 단계 수")]
    body, _ = split_options(item["prompt"])
    symbol = r"[a-z](?:_\{?\d+\}?)?"
    names = rf"\$\s*{symbol}(?:\s*,\s*{symbol})*\s*\$"
    declarations = rf"(?:미지수|변수|상수|실수|자연수|정수|유리수|양수|음수)\s*({names}(?:\s*(?:,|와|과)\s*{names})*)"
    declared = set()
    for group in re.findall(declarations, body):
        declared.update(re.findall(symbol, group.replace("{", "").replace("}", "")))
    readings.append(("prompt_variables", len(declared), 4, "발문에서 수로 명시한 서로 다른 문자 수"))
    # A printed numerical denominator is observable even for a proof-only manuscript.
    fraction = r"(?:/|\bover\b)\s*\{?\s*(\d{1,100})(?!\d)|\\(?:d?frac|tfrac)\s*\{[^{}]*\}\s*\{\s*(\d{1,100})\s*\}"
    denominators = [int(a or b) for a, b in re.findall(fraction, "\n".join(steps))]
    if denominators:
        readings.append(("solution_denominator", max(denominators), 100, "작성 풀이에 표기한 수치 분모"))
    model = item.get("verification") or {}
    if model.get("kind") in {"finite", "polynomial"}:
        proof = check_model(model, measure_denominators=True)
        readings.append(("model_denominator", proof["max_denominator"], 100, "선언형 검산 중간 기약분모"))
        variables = len(model["domains"]) if model["kind"] == "finite" else 1
        readings.append(("model_variables", variables, 4, "선언형 검산 변수 수"))
    return [{"kind": kind, "value": value, "threshold": threshold, "basis": basis}
            for kind, value, threshold, basis in readings if value >= threshold]


def check_item(item):
    prompt = item["prompt"]
    body, options = split_options(prompt)
    stem, _, _ = response_parts(body)
    prose = MATH.sub("□", body)
    if (re.search(r"만족하는|만족한다|만족(?:시키)?도록\s*하는|임의의\s+(?:두\s+)?(?:실수|정수|자연수|원소)|"
                  r"구하여라|구하라|쓰시오|구하면\?|구한 것은\?|얼마인가\?|다음 중|적절한|"
                  r"대략|가장 가까운 값|(?<![가-힣])약\s*(?=□|\d)|(?:아래|위)(?:의)?\s*그림|"
                  r"그래프를\s*(?:그리고|그리시오)|(?:서술|설명|증명|판별|논술|나타내|작성)(?:하시오|시오|하고|하여라)|풀이\s*과정을\s*(?:쓰|적|보이)", prose)
        or ("알맞은" in prose and not BLANK_OPENING.search(prose))):
        raise ValueError("공통기준의 발문 어휘와 응답 요구를 확인하세요.")
    labelled = re.findall(r"(?m)^\s*\(([가나다라마바사])\)\s+(.+)$", prose)
    if len(labelled) >= 2 and not BLANK_OPENING.search(prose) and (
        "".join(k for k, _ in labelled) != "가나다라마바사"[:len(labelled)]
        or any(not v.rstrip().endswith(".") for _, v in labelled)
    ):
        raise ValueError("상자의 조건은 (가), (나) 순서의 완결문으로 쓰세요.")
    if "ㄱ." in prose and "ㄴ." in prose and FIXED_MULTI not in body:
        raise ValueError("합답형에는 공통기준의 고정 질문을 사용하세요.")
    if (item.get("mode") == "문항 제작" or item.get("exam_style") == "평가원") and re.search(r"옳지 않은 것은\?|될 수 없는 것은\?", prose):
        raise ValueError("평가원형 문항의 질문은 긍정형으로 설계하세요.")
    figures = item.get("figures", [])
    if not isinstance(figures, list) or any(not isinstance(f, dict) for f in figures):
        raise ValueError("그림 명세는 문항별 목록에 적으세요.")
    if any(f.get("placement", "problem") == "problem" for f in figures) and not FIGURE_REFERENCE.search(prose):
        raise ValueError("본문에서 그래프나 도형을 소개할 때 그림을 참조하세요.")
    if options:
        if not stem.rstrip().endswith("?"):
            raise ValueError("5지선다형의 질문은 물음표로 끝나야 합니다.")
        mark = item.get("choice_label")
        if mark not in tuple(MARKS):
            raise ValueError("선택형의 정답 번호를 ①~⑤ 중 하나로 지정하세요.")
        canonical = [re.sub(r"[\s$`~]", "", x) for x in options]
        if len(set(canonical)) != 5:
            raise ValueError("중복된 선택지가 있습니다.")
        keys = [option_key(x) for x in options]
        known = [k for k in keys if k is not None]
        if len(known) != len(set(known)):
            raise ValueError("수학적으로 같은 선택지가 있습니다.")
        if all(k and k[0] == "scalar" for k in keys) and keys != sorted(keys):
            raise ValueError("수치 선지는 크기의 오름차순으로 배치하세요.")
        answer_key = option_key(item["answer"])
        marked = keys[MARKS.index(mark)]
        if answer_key is not None and (marked is not None or answer_key in known) and marked != answer_key:
            raise ValueError("수치 정답과 선택지 번호가 다릅니다.")
    else:
        if item.get("choice_label") or not stem.rstrip().endswith("구하시오.") or not numeric_answer(item["answer"]):
            raise ValueError("단답형은 ‘구하시오.’로 끝나며 정답은 1~999의 자연수 하나여야 합니다.")
        if re.search(r"(?:범위|집합|조건|좌표|순서쌍|이유|관계|방정식|일반항)(?:을|를)\s*구하시오\.$|"
                     r"(?:각각|모두)\s*구하시오\.$", MATH.sub("□", stem.rstrip())):
            raise ValueError("학생이 답란에 쓸 자연수 한 개를 질문에 명시하세요.")


def check_set(items):
    for item in items:
        check_item(item)
    counts = Counter(i["choice_label"] for i in items if i.get("choice_label"))
    if counts.total() == 21 and any(counts[m] not in (4, 5) for m in MARKS):
        raise ValueError("선택형 21문항의 정답 번호는 각각 4~5회가 되도록 조립하세요.")


def automatic_options(prompt, answer, index):
    """Keep the mathematical target when the generator produces a non-natural answer."""
    if numeric_answer(answer):
        return prompt, {}

    def number(value):
        if value.denominator == 1:
            return str(value.numerator)
        sign = "-" if value < 0 else ""
        return f"{sign}{{{abs(value.numerator)}}} over {{{value.denominator}}}"

    pair = re.fullmatch(r"\(([^,]+),\s*([^,]+)\)", answer)
    if pair:
        a, b = (Fraction(v) for v in pair.groups())
        # All five positions can be correct for the same visible arrangement.
        cells = [(0, 0), (0, 1), (0, 2), (1, 0), (1, 1)]
        row, col = cells[index]
        bottom = b - col
        if b > 0 and bottom <= 0:
            bottom = b - min(col, (b.numerator - 1) // b.denominator)
        values = [(a + i - row, bottom + j) for i, j in cells]
        values.remove((a, b))
        values.insert(index, (a, b))
        options = ["$(" + number(x) + ",~" + number(y) + ")$" for x, y in values]
    else:
        value = Fraction(answer)
        step = Fraction(1, value.denominator)
        options = ["$" + number(value + (n - index) * step) + "$" for n in range(5)]
    prompt = normalize_prompt(prompt + "\n" + "\n".join(m + " " + v for m, v in zip(MARKS, options)))
    return prompt, {"choice_label": MARKS[index], "choices": options, "columns": 3 if pair else 5}
