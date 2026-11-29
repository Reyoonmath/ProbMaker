"""Student prompts, parameter recipes and worked solutions for supported item types."""

from __future__ import annotations

from fractions import Fraction


def shift_text(shift: int | Fraction) -> str:
    if shift > 0:
        return f"x-{shift}"
    if shift < 0:
        return f"x+{-shift}"
    return "x"


def equation(h: int) -> str:
    return "x^2" + (f"-{2 * h}x" if h > 0 else f"+{-2 * h}x" if h < 0 else "") + "+k=0"


def problem_text(spec: dict) -> str:
    kind = spec["family"]
    if kind in {"composition", "ordered_roots"}:
        h, d = spec["axis"], spec["shift"]
        stem = (
            f"최고차항의 계수가 양수인 이차함수 $y=f(x)$의 그래프는 대칭축이 $x={h}$이고, "
            "$x$축과 만나는 서로 다른 두 점의 $x$좌표는 모두 양수이다. "
        )
        eq = f"$(f∘f)({shift_text(d)})=0$"
        if kind == "composition":
            return stem + f"방정식 {eq}의 서로 다른 모든 실근의 합을 구하시오."
        return stem + (
            f"방정식 {eq}의 서로 다른 네 실근을 작은 것부터 $p,q,r,s$라 하자. "
            "$p+2q+2r+s$의 값을 구하시오."
        )
    if kind in {"composition_preimages", "composition_zero"}:
        inputs = ", ".join(f"${value}$" for value in spec["inputs"])
        if kind == "composition_zero":
            return (
                "최고차항의 계수가 $1$인 이차함수 $f(x)$와 이차함수 $g(x)$가 다음 조건을 만족시킨다.\n"
                f"(가) 방정식 $g(f(x))=0$의 서로 다른 네 실근은 각각 {inputs}이다.\n"
                f"(나) $g({spec['zero']})=0$이다.\n"
                "함수 $f(x)$의 최솟값으로 가능한 서로 다른 모든 값의 합을 구하시오."
            )
        return (
            "최고차항의 계수가 $1$인 이차함수 $f(x)$와 이차함수 $g(x)$가 있다. "
            f"곡선 $y=g(f(x))$가 $x$축과 만나는 네 점의 $x$좌표는 각각 {inputs}이다. "
            f"곡선 $y=g(x)$의 대칭축이 직선 $x={spec['outer_axis']}$일 때, "
            "$f(x)$의 최솟값을 구하시오."
        )
    if kind == "folded_levels":
        m, b, total = spec["minimum"], spec["offset"], spec["sum_x"]
        return (
            f"최솟값이 ${m}$인 이차함수 $f(x)$가 있다. 양수 $k$에 대하여 두 그래프 "
            f"$y=|f(x)-{b}|$과 $y=k$가 서로 다른 세 점에서 만난다. "
            f"세 교점의 $x$좌표의 합이 ${total}$일 때, $x$좌표가 가운데인 교점의 좌표를 구하시오."
        )
    h, left, right = spec["axis"], spec["left"], spec["right"]
    if kind == "interval":
        return (
            f"이차방정식 ${equation(h)}$의 서로 다른 두 실근이 모두 ${left}<x<{right}$을 "
            "만족하도록 하는 정수 $k$의 개수를 구하시오."
        )
    if kind == "root_gap":
        return (
            f"이차방정식 ${equation(h)}$의 두 실근 $p$, $q$가 다음 조건을 만족시킨다.\n"
            f"(가) ${left}<p<q<{right}$이다.\n"
            f"(나) $q-p geq {2*spec['radius']}$이다.\n"
            "가능한 정수 $k$의 개수를 구하시오."
        )
    if kind == "area":
        return (
            f"둘레가 ${4 * h}$인 직사각형의 가로 길이 $x$는 ${left}<x≤{right}$을 만족한다. "
            "넓이가 $S$가 되는 가로 길이가 정확히 두 개일 때, 가능한 정수 $S$의 개수를 구하시오."
        )
    raise ValueError(f"등록된 출제 유형이 없습니다: {kind}")


def publication_text(spec):
    """Apply the current condition layout without changing historical source templates."""
    draft = problem_text(spec)
    if spec["family"] == "composition_preimages":
        inputs = ", ".join(f"${value}$" for value in spec["inputs"])
        return (
            "최고차항의 계수가 $1$인 이차함수 $f(x)$와 이차함수 $g(x)$가 다음 조건을 만족시킨다.\n"
            f"(가) 곡선 $y=g(f(x))$가 $x$축과 만나는 네 점의 $x$좌표는 각각 {inputs}이다.\n"
            f"(나) 곡선 $y=g(x)$의 대칭축은 직선 $x={spec['outer_axis']}$이다.\n"
            "$f(x)$의 최솟값을 구하시오."
        )
    if spec["family"] in {"composition", "ordered_roots"}:
        return (
            "그림과 같이 최고차항의 계수가 양수인 이차함수 $y=f(x)$의 그래프가 다음 조건을 만족시킨다.\n"
            f"(가) 그래프의 대칭축은 직선 $x={spec['axis']}$이다.\n"
            "(나) 그래프가 $x$축과 만나는 서로 다른 두 점의 $x$좌표는 모두 양수이다.\n"
            "방정식 " + draft.split("방정식 ", 1)[1]
        )
    return draft.replace("만족하도록 하는", "만족시키는").replace("만족한다.", "만족시킨다.")


def check_spec(spec: dict) -> None:
    kind = spec.get("family")
    fields = {
        "composition": ("axis", "shift"),
        "ordered_roots": ("axis", "shift"),
        "composition_preimages": ("outer_axis",),
        "composition_zero": ("zero",),
        "folded_levels": ("minimum", "offset", "sum_x"),
        "interval": ("axis", "left", "right"),
        "root_gap": ("axis", "left", "right", "radius"),
        "area": ("axis", "left", "right"),
    }
    if kind not in fields or any(type(spec.get(key)) is not int for key in fields[kind]):
        raise ValueError("지원하는 수학 유형과 정수 매개변수를 확인하세요.")
    if kind in {"composition", "ordered_roots"} and spec["axis"] <= 0:
        raise ValueError("서로 다른 두 양의 영점의 중점은 양수여야 합니다.")
    if kind in {"composition_preimages", "composition_zero"}:
        inputs = spec.get("inputs")
        if (
            not isinstance(inputs, list)
            or len(inputs) != 4
            or any(type(value) is not int for value in inputs)
            or inputs != sorted(set(inputs))
        ):
            raise ValueError("서로 다른 네 정수 입력값을 작은 것부터 지정하세요.")
        if inputs[0] + inputs[3] != inputs[1] + inputs[2]:
            raise ValueError("두 입력값 쌍의 중점이 같아야 합니다.")
    if kind == "folded_levels" and not spec["minimum"] < spec["offset"] > 0:
        raise ValueError("접하는 아래쪽 높이와 양의 이동량을 확인하세요.")
    if kind in {"interval", "area", "root_gap"}:
        left, h, right = spec["left"], spec["axis"], spec["right"]
        if not left < h < right:
            raise ValueError("꼭짓점이 지정 구간 내부에 있어야 합니다.")
        if kind == "area" and not 0 <= left < right < 2 * h:
            raise ValueError("직사각형의 변의 길이가 양수가 되는 범위를 확인하세요.")
        if kind == "root_gap" and not 1 < spec["radius"] < min(h-left, right-h):
            raise ValueError("두 근의 간격과 열린 끝점이 각각 후보를 제한해야 합니다.")


def source_analysis(spec: dict) -> dict:
    check_spec(spec)
    kind = spec["family"]
    if kind in {"composition", "ordered_roots", "composition_preimages", "composition_zero", "folded_levels"}:
        idea = "합성함수의 영점에서 안쪽 함수의 값은 바깥 함수의 두 영점 중 하나이다. 각 영점의 두 입력을 대칭축으로 짝짓는다."
        potential = "최종 출력이 0인 입력값들을 주고, 두 중간 출력이 바깥 함수의 영점임을 이용해 안쪽 함수를 복원할 수 있다."
        if kind == "folded_levels":
            idea = "절댓값에서 가능한 두 높이를 나누고 같은 높이의 두 점을 대칭축으로 짝짓는다."
            potential = "두 높이 중 하나가 꼭짓점에 닿는 조건으로 새 교점 문제를 구성할 수 있다."
        elif kind == "ordered_roots":
            idea = "이미 주어진 네 근에서 대칭인 바깥 쌍과 안쪽 쌍의 합을 사용한다."
            potential = "대칭인 네 근의 위치에 대한 새 조건이 두 쌍을 어떻게 가르는지 물을 수 있다."
        return {
            "course": "공통수학2",
            "unit": "함수와 그래프",
            "topic": "합성함수" if kind in {"composition", "composition_preimages", "composition_zero"} else "이차함수 그래프의 대칭",
            "idea": idea,
            "group": "이차함수의 높이별 교점과 대칭",
            "difficulty": [3, "높이를 구분하고 교점 수와 대칭 관계를 연결해야 한다."],
            "centrality": [5, "함숫값의 역추적과 이차함수 그래프의 대칭이 답을 직접 결정한다."],
            "potential": [5, potential],
        }
    return {
        "course": "공통수학1",
        "unit": "방정식과 부등식",
        "topic": "이차방정식의 실근의 위치",
        "idea": "꼭짓점 양쪽에서 같은 높이가 나오는 구간의 공통 부분을 찾는다.",
        "group": "구간 안 두 근의 위치",
        "difficulty": [3, "양 끝점의 높이와 중근을 함께 확인한다."],
        "centrality": [5, "실근의 위치를 이차함수의 그래프로 해석한다."],
        "potential": [5, "같은 넓이를 만드는 서로 다른 가로 길이의 조건으로 옮길 수 있다."],
    }


def plan_variant(source: dict, mode: str, ordinal: int) -> tuple[dict, str, str] | None:
    kind = source["family"]
    if kind == "composition":
        h, d = source["axis"], source["shift"]
        if mode == "숫자변형":
            # A zero shift is a different input structure from an explicit translation.
            new_shift = d + ordinal if d > 0 else d - ordinal if d < 0 else 0
            # A negative shift and an equal axis increment cancel in the requested sum.
            new_axis = h + (2 * ordinal if d < 0 else ordinal)
            return (
                {"family": kind, "axis": new_axis, "shift": new_shift},
                "수치 변경",
                "축의 위치와 평행이동량을 조절한다. 두 양의 높이에서 실근이 두 개씩 생기는 판단을 재사용한다.",
            )
        if ordinal in (1, 2):
            center = h + d
            near = 1 + abs(d) % 3
            far = near + 1 + (h + abs(d)) % 2
            inputs = [center - far, center - near, center + near, center + far]
            if ordinal == 2:
                return (
                    {"family": "composition_zero", "inputs": inputs, "zero": far**2 + 1},
                    "한 영점에서 가능한 두 원상 배정", "알려진 바깥 영점이 어느 입력쌍의 출력인지 두 경우를 모두 복원한다.",
                )
            return (
                {
                    "family": "composition_preimages",
                    "inputs": inputs,
                    "outer_axis": h + near + far,
                },
                "합성함수 그래프의 교점 해석",
                (
                    "합성함수의 그래프와 $x$축의 교점에서 $f(x)$가 바깥 함수의 두 영점 중 하나임을 알아내고, "
                    "두 포물선의 대칭성을 이용해 $f(x)$의 최솟값을 구한다."
                ),
            )
        # Giving the number of roots permits a symmetry-only shortcut around the original split.
    if kind == "interval":
        h, left, right = source["axis"], source["left"], source["right"]
        if mode == "숫자변형":
            return (
                {"family": kind, "axis": h + ordinal, "left": left, "right": right + 2 * ordinal},
                "수치 변경",
                "양쪽 경계까지의 거리 순서를 보존하여 같은 쪽 끝이 허용 범위를 정한다.",
            )
        if ordinal == 1:
            # Place the more restrictive endpoint on the closed side so equality changes the answer.
            near, far = sorted((h - left, right - h))
            extra = max(0, 2 - near)
            near, far = near + extra, max(far + extra, near + extra + 1)
            axis = far + abs(h) + 1
            return (
                {"family": "area", "axis": axis, "left": axis - far, "right": axis + near},
                "상황 전환",
                "두 실근을 같은 넓이를 만드는 두 가로 길이로 해석하고 닫힌 끝점을 확인한다.",
            )
        if ordinal == 2:
            near = 3 + min(h-left, right-h) % 4
            return (
                {"family": "root_gap", "axis": h, "left": h-near, "right": h+near+1,
                 "radius": near-1},
                "두 근의 위치와 최소 간격", "두 근이 안쪽에 있어야 하는 상한과 두 근의 간격이 정하는 하한의 등호를 구별한다.",
            )
    if kind == "composition_preimages" and mode == "숫자변형":
        return (
            {
                "family": kind,
                "inputs": [value + ordinal for value in source["inputs"]],
                "outer_axis": source["outer_axis"] + ordinal,
            },
            "수치 변경",
            "네 입력을 대칭인 두 쌍으로 묶고, 두 중간 출력의 합으로 안쪽 함수의 최솟값을 구한다.",
        )
    if kind == "folded_levels" and mode == "숫자변형":
        return (
            {
                "family": kind,
                "minimum": source["minimum"] - ordinal,
                "offset": source["offset"] + ordinal,
                "sum_x": source["sum_x"] + 3 * ordinal,
            },
            "수치 변경",
            "세 교점 중 하나가 꼭짓점에서 생기는 경우를 다시 판정한다.",
        )
    return None


def recipe_curriculum(spec):
    profile, family = source_analysis(spec), spec["family"]
    concepts = {
        "composition": ["합성함수의 영점", "이차함수의 대칭"],
        "ordered_roots": ["이차함수의 대칭"],
        "composition_preimages": ["합성함수의 원상", "이차함수의 대칭과 최솟값"],
        "composition_zero": ["합성함수의 원상", "이차함수의 대칭과 최솟값"],
        "folded_levels": ["절댓값 그래프의 교점", "이차함수의 대칭"],
        "interval": ["이차방정식의 근의 위치", "구간의 양 끝값"],
        "root_gap": ["이차방정식의 근의 위치", "두 근의 간격"],
        "area": ["이차함수의 최댓값", "이차방정식의 근의 위치"],
    }[family]
    return {
        "course": profile["course"], "unit": profile["unit"], "in_scope": True,
        "achievement_standards": [{"composition": "10공수2-03-02", "composition_preimages": "10공수2-03-02",
                                   "composition_zero": "10공수2-03-02", "ordered_roots": "10공수2-03-01",
                                   "root_gap": "10공수1-02-04",
                                   "folded_levels": "10공수2-03-01", "interval": "10공수1-02-04",
                                   "area": "10공수1-02-04"}[family]],
        "concepts": concepts, "scope_reason": profile["centrality"][1],
    }


def generated_evidence(spec, mode, choice):
    profile, family = source_analysis(spec), spec["family"]
    result = {"learning_point": profile["idea"], "curriculum_check": recipe_curriculum(spec)}
    if mode == "숫자변형":
        return result
    if family == "composition_zero":
        x1, x2, x3, x4 = spec["inputs"]
        zero = spec["zero"]
        cue = f"$g({zero})=0$"
        result["learning_point"] = "네 입력을 두 출력으로 묶고, 알려진 영점을 어느 출력에 배정하는지에 따라 가능한 최솟값을 모두 복원한다."
        design = {
            "cue": cue, "step": 2, "source_unit_focus": "안쪽 함수의 출력이 바깥 함수의 두 영점이라는 판단이 두 배정을 결정한다.",
            "conditions": [
                {"clause": "최고차항의 계수가 $1$", "step": 2, "without": "포물선의 폭을 바꾸면 알려진 높이까지의 차가 달라진다."},
                {"clause": "서로 다른 네 실근", "step": 1, "without": "서로 다른 두 높이에 두 입력씩 대응한다고 정할 수 없다."},
                {"clause": cue, "step": 2, "without": "두 영점과 안쪽 함수를 함께 평행이동하면 최솟값을 바꿀 수 있다."}],
            "condition_flow": "두 입력쌍이 정하는 높이에 알려진 영점을 각각 대응시킨다.",
            "shortest_solution": "가까운 쌍과 먼 쌍 중 하나의 높이가 알려진 영점이다. 두 배정 모두 다른 영점을 정할 수 있다.",
            "load_balance": "두 배정에서 축까지의 거리의 제곱을 각각 한 번 뺀다.",
            "existence": "각 배정에서 두 높이를 근으로 하는 이차함수 g를 택하면 네 입력을 정확히 얻는다.",
            "unique_answer": f"각 쌍의 거리는 ({x4}−({x1}))/2와 ({x3}−({x2}))/2이며 서로 다르므로 두 최솟값을 각각 한 번 더한다.",
            "boundary": "네 입력이 다르므로 같은 높이의 중근은 없고 두 배정은 서로 다른 최솟값을 준다.",
            "originality": "바깥 영점 중 하나만 지정하여 원상 쌍의 두 배정과 각각의 실현 가능성을 묻는다.",
        }
    elif family == "root_gap":
        h, left, right, radius = (spec[k] for k in ("axis","left","right","radius"))
        cue = f"$q-p geq {2*radius}$"
        result["learning_point"] = "두 근의 중점에서 잰 거리로 위치와 간격을 함께 나타내고 양 끝 등호의 방향을 결정한다."
        design = {
            "cue": cue, "step": 2, "source_unit_focus": "두 실근이 모두 허용 범위 안에 있어야 거리의 상한이 정해진다.",
            "conditions": [
                {"clause": f"${left}<p<q<{right}$", "step": 1, "without": "간격에 상한이 없어 정수 후보가 무한히 많아진다."},
                {"clause": cue, "step": 2, "without": "두 근이 중점에서 1씩 떨어진 경우까지 포함된다."}],
            "condition_flow": "열린 양 끝에서 허용 반경의 상한을, 최소 간격에서 하한을 얻는다.",
            "shortest_solution": "근의 공식으로 두 근을 직접 써도 위치의 좁은 쪽과 간격의 등호를 모두 확인한다.",
            "load_balance": "거리 제곱의 정수 범위를 한 번 세면 된다.",
            "existence": f"두 근을 {h-radius}, {h+radius}로 택하면 간격의 하한이 달성된다.",
            "unique_answer": "중점에서 근까지의 거리 제곱마다 정수 k 하나가 대응한다.",
            "boundary": "최소 간격에서 등호가 허용되고 허용 범위의 양 끝에서는 제외된다.",
            "originality": "근의 위치만 보던 원문에 두 근 사이의 간격에서 오는 반대쪽 경계를 결합한다.",
        }
    elif family == "area":
        h, left, right = spec["axis"], spec["left"], spec["right"]
        upper, lower = h*h, h*h - (right-h)**2
        cue = f"${left}<x≤{right}$"
        result["learning_point"] = "같은 넓이의 두 가로 길이를 꼭짓점 양쪽에서 찾고, 더 가까운 닫힌 끝의 높이를 포함한다."
        design = {
            "cue": cue, "step": 2,
            "source_unit_focus": "이차방정식의 두 근이 모두 제한 범위에 드는지 판단한다. 둘레로 넓이식을 세운 뒤에도 같은 높이의 두 근과 허용 양 끝을 함께 검사해야 한다.",
            "conditions": [
                {"clause": f"둘레가 ${4*h}$", "step": 1, "without": "같은 가로 길이에도 세로 길이와 넓이를 자유롭게 바꿀 수 있다."},
                {"clause": cue, "step": 2, "without": f"오른쪽 끝을 열면 가로 길이 {right}가 빠져 넓이 {lower}가 제외된다."},
                {"clause": "정확히 두 개", "step": 2, "without": f"한 개도 허용하면 꼭짓점의 넓이 {upper}가 추가된다."},
            ],
            "condition_flow": "둘레에서 넓이의 포물선을 구한 뒤 허용 구간과 교점 수를 함께 적용한다.",
            "existence": f"넓이 {lower}는 가로 {2*h-right}와 {right}에서 동시에 실현된다.",
            "unique_answer": f"두 근이 허용되는 정수 넓이를 모두 모으면 {lower} 이상 {upper} 미만이다.",
            "boundary": f"오른쪽 끝 {right}는 포함하고 꼭짓점 {h}에서 생기는 중근은 제외한다.",
            "shortest_solution": "대칭인 두 가로 길이를 바로 써도 좁은 쪽 경계와 등호를 판단해야 한다.",
            "load_balance": "곱을 한 번 완전제곱으로 정리하고, 열린 끝과 닫힌 끝의 역할을 비교한다.",
            "originality": "두 근의 범위를 같은 넓이를 실현하는 두 직사각형으로 읽고 새로 허용된 끝점을 판정한다.",
        }
    else:
        a, b, _, d = spec["inputs"]
        center, outer = (a+d)//2, spec["outer_axis"]
        near, far = center-b, center-a
        minimum = Fraction(2*outer-near**2-far**2, 2)
        roots = (minimum + near**2, minimum + far**2)
        cue = ", ".join(f"${x}$" for x in spec["inputs"])
        result["learning_point"] = "네 원상을 같은 높이의 두 쌍으로 나누고 바깥 함수의 축에서 안쪽 함수의 최솟값을 결정한다."
        design = {
            "cue": cue, "step": 2,
            "source_unit_focus": "합성함수의 영점을 중간 출력으로 역추적한다. 안쪽 함수의 두 높이가 바깥 함수의 서로 다른 두 영점임을 연결해야 최솟값이 정해진다.",
            "conditions": [
                {"clause": "최고차항의 계수가 $1$", "step": 3, "without": "안쪽 포물선의 폭을 바꾸면 두 높이의 차와 최솟값이 달라진다."},
                {"clause": cue, "step": 2, "without": "같은 중점을 유지해도 두 쌍 사이의 거리를 바꾸면 최솟값이 바뀐다."},
                {"clause": f"$x={outer}$", "step": 4, "without": "두 함수를 서로 보상하도록 수직·수평 이동하면 네 원상은 그대로이고 최솟값이 달라진다."},
            ],
            "condition_flow": "원상의 대칭으로 얻은 두 높이를 바깥 포물선의 두 영점에 대응시켜 그 합을 정한다.",
            "existence": f"f(x)=(x-({center}))²+({minimum}), g(t)=(t-({roots[0]}))(t-({roots[1]}))로 네 교점을 얻는다.",
            "unique_answer": f"두 높이의 합은 2m+{near**2+far**2}={2*outer}이므로 m은 하나다.",
            "boundary": f"축에서 거리가 {near}, {far}로 서로 다른 양수여서 중근이나 같은 높이의 중복이 없다.",
            "shortest_solution": "근과 계수의 관계로 계산을 줄여도 네 입력의 짝과 바깥 두 영점의 합을 사용한다.",
            "load_balance": "두 대칭축의 역할을 발견한 뒤 일차방정식 하나를 푼다.",
            "originality": "이동한 근의 합을 세던 원문에서, 주어진 네 원상을 역추적하여 다른 함수의 최솟값을 복원한다.",
        }
    if choice:
        design["option_reason"] = "정확한 답 주변의 같은 간격으로 배치한다. 값을 역으로 넣어도 발문의 조건을 함께 확인해야 한다."
    result.update(design=design, difficulty_check={"relation": "동등", "reason": design["originality"]})
    return result


def solution(spec: dict) -> tuple[str, list[str]]:
    check_spec(spec)
    kind = spec["family"]
    if kind == "composition_zero":
        x1, x2, x3, x4 = spec["inputs"]
        center, zero = Fraction(x1+x4, 2), spec["zero"]
        low, high = zero-(x1-center)**2, zero-(x2-center)**2
        return str(low+high), [
            f"바깥 함수의 두 영점에 네 입력이 두 개씩 대응한다. 합이 같은 입력쌍은 ({x1}, {x4})와 ({x2}, {x3})이므로 안쪽 함수의 대칭축은 $x={center}$이다.",
            f"최솟값은 각 쌍의 높이에서 축까지 거리의 제곱을 뺀 값이다. 알려진 높이 ${zero}$를 먼 쌍에 배정하면 ${low}$, 가까운 쌍에 배정하면 ${high}$이다.",
            f"각 배정에서 두 높이를 근으로 갖는 이차함수를 택할 수 있다. 두 값의 합은 ${low+high}$이다.",
        ]
    if kind == "root_gap":
        h, left, right, radius = (spec[k] for k in ("axis","left","right","radius"))
        near = min(h-left, right-h)
        return str(near**2-radius**2), [
            f"두 근은 ${h}-sqrt{{d}}$, ${h}+sqrt{{d}}$이고 $d={h*h}-k$이다. 두 근이 모두 안에 있으려면 $0<d<{near**2}$이다.",
            f"간격은 $2 sqrt{{d}}$이므로 $d geq {radius**2}$이다. 따라서 가능한 정수 $d$와 정수 $k$는 각각 ${near**2-radius**2}$개다.",
        ]
    if kind in {"composition", "ordered_roots"}:
        h, d = spec["axis"], spec["shift"]
        center = h + d
        lines = [
            (
                f"$f(x)=0$의 두 근을 $u,v$라 하자. 주어진 방정식은 $f({shift_text(d)})=u$ 또는 "
                f"$f({shift_text(d)})=v$와 같다."
            ),
            (
                "포물선이 위로 열리고 $x$축과 서로 다른 두 점에서 만나므로 최솟값은 음수이다. "
                "$u,v$는 서로 다른 양수이므로 두 수평선은 각각 포물선과 두 점에서 만나고, 두 방정식의 실근은 겹치지 않는다."
            ),
            (
                f"$y=f({shift_text(d)})$의 대칭축은 $x={center}$이다. 같은 높이에서 만나는 두 점의 "
                f"$x$좌표의 합은 ${2 * center}$이다."
            ),
        ]
        if kind == "ordered_roots":
            lines.append(
                f"축에서 먼 두 근과 가까운 두 근이 각각 짝을 이룬다. $p+s=q+r={2 * center}$이므로 "
                f"$(p+s)+2(q+r)={6 * center}$이다."
            )
            return str(6 * center), lines
        lines.append(f"두 높이에서 얻은 네 실근의 합은 ${2 * center}+{2 * center}={4 * center}$이다.")
        return str(4 * center), lines
    if kind == "composition_preimages":
        first, second, third, fourth = spec["inputs"]
        outer_axis = spec["outer_axis"]
        center = Fraction(first + fourth, 2)
        near_square, far_square = (second - center) ** 2, (first - center) ** 2
        minimum = outer_axis - (near_square + far_square) / 2
        return str(minimum), [
            (
                "네 교점의 $x$좌표는 방정식 $g(f(x))=0$의 실근이다. 이때 $f(x)$는 이차방정식 "
                "$g(t)=0$의 근이다. 하나의 $t$에 대하여 $f(x)=t$의 실근은 많아야 두 개다. "
                "서로 다른 $x$값이 네 개이므로 $g(t)=0$은 서로 다른 두 실근을 갖고, 각 실근에 "
                "두 개의 $x$값이 대응한다."
            ),
            (
                "포물선 $y=f(x)$에서 같은 높이에 있는 두 점은 대칭축에서 같은 거리에 있다. "
                "네 $x$좌표를 합이 같은 두 쌍으로 나누면 양 끝의 두 수와 가운데 두 수가 각각 한 쌍이다. "
                f"따라서 $f({first})=f({fourth})$, $f({second})=f({third})$이고, 각 쌍의 평균이 ${center}$이므로 "
                f"대칭축은 $x={center}$이다."
            ),
            (
                f"최솟값을 $m$이라 하자. 최고차항의 계수가 $1$이므로 $f(x)=({shift_text(center)})^{{2}} + m$이다. "
                f"그러므로 $g(t)=0$의 두 실근은 $f({second})=m+{near_square}$, $f({first})=m+{far_square}$이다."
            ),
            (
                f"곡선 $y=g(x)$의 대칭축이 $x={outer_axis}$이므로 두 실근의 합은 ${2 * outer_axis}$이다. "
                f"$(m+{near_square})+(m+{far_square})={2 * outer_axis}$에서 $m={minimum}$이다."
            ),
        ]
    if kind == "folded_levels":
        m, b, total = spec["minimum"], spec["offset"], spec["sum_x"]
        a, k = Fraction(total, 3), b - m
        return f"({a}, {k})", [
            f"교점에서는 $|f(x)-{b}|=k$이므로 $f(x)={b}+k$ 또는 $f(x)={b}-k$이다.",
            (
                f"${b}+k$는 최솟값 ${m}$보다 크므로 첫 번째 수평선은 포물선과 두 점에서 만난다. "
                f"교점이 총 세 개이려면 두 번째 수평선은 꼭짓점에서 만나야 한다. 따라서 ${b}-k={m}$에서 $k={k}$이다."
            ),
            (
                f"꼭짓점의 $x$좌표를 $a$라 하자. 나머지 두 교점은 $x=a$에 대하여 대칭이므로 세 "
                f"$x$좌표의 합은 $3a={total}$이다. 가운데 교점은 $x={a}$에 있고 그 높이는 $k={k}$이다."
            ),
        ]
    h, left, right = spec["axis"], spec["left"], spec["right"]
    maximum = h * h
    yl, yr = maximum - (h - left) ** 2, maximum - (right - h) ** 2
    bound = max(yl, yr)
    inclusive = kind == "area" and yr > yl
    symbol = "≤" if inclusive else "<"
    count = maximum - bound - (0 if inclusive else 1)
    target = "S" if kind == "area" else "k"
    first = (
        f"세로 길이는 ${2 * h}-x$이다. 넓이는 $S=x({2 * h}-x)={maximum}-(x-{h})^2$이다."
        if kind == "area"
        else f"주어진 식을 $k={maximum}-({shift_text(h)})^2$으로 바꾸자."
    )
    return str(count), [
        first,
        (
            f"꼭짓점 양쪽에서 각각 한 번 만나야 한다. 두 끝점에서의 높이는 ${yl}$, ${yr}$이다. "
            f"양쪽에 공통인 높이는 ${bound}{symbol}{target}<{maximum}$이다."
        ),
        f"이 범위에 들어가는 정수는 모두 ${count}$개다.",
    ]
