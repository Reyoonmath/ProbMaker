"""Independent exact derivation from the question parameters only."""

from __future__ import annotations

from fractions import Fraction

from .exact import check_model
from .files import digest, encoded
from .quality import DESIGNED, text_field


def blind_solve(problem: dict) -> dict:
    kind = problem["family"]
    if kind == "composition_zero":
        a, b, c, d = problem["inputs"]
        if not a < b < c < d or a+d != b+c:
            raise ValueError("서로 다른 네 입력이 같은 합의 두 쌍을 이루어야 합니다.")
        # If f(x)=x²+Bx+C and f(x)=z at u,v, then C=z+uv.
        constants = [problem["zero"]+a*d, problem["zero"]+b*c]
        minima = [value-Fraction((a+d)**2, 4) for value in constants]
        return {"answer": str(sum(minima)), "method": "영점 배정과 근의 곱",
                "proof": f"알려진 영점에 배정하는 쌍에 따라 상수항이 {constants} 중 하나다. "
                         "다른 쌍의 높이를 둘째 영점으로 택하면 두 배정 모두 가능하다."}
    if kind == "root_gap":
        h, left, right, radius = (problem[k] for k in ("axis", "left", "right", "radius"))
        # k at a boundary root t is t(2h-t); the separation is sqrt(discriminant).
        lower = max(left*(2*h-left), right*(2*h-right))
        upper = h*h-radius*radius
        return {"answer": str(max(0, upper-lower)), "method": "끝점 함수값과 판별식",
                "proof": f"두 끝에서 이차식이 양수이므로 k>{lower}이고, 판별식으로 k≤{upper}이다."}
    # Algebraic verification uses root pairs/Vieta, independent of the graph-based manuscript.
    if kind in {"composition", "ordered_roots"}:
        h, d = problem["axis"], problem["shift"]
        if h <= 0:
            raise ValueError("두 양근의 중점과 축이 모순입니다.")
        center = h + d
        factor = 4 if kind == "composition" else 6
        return {
            "answer": str(factor * center),
            "root_count": 4,
            "pair_sum": 2 * center,
            "method": "근과 계수의 관계",
            "proof": (
                f"f(t)=A(t-u)(t-v), A>0, 0<u<v, u+v=2·{h}. 높이 w=u,v에서 "
                "판별식은 A²(u-v)²+4Aw>0이다. 두 근의 합은 u+v이고 서로 다른 높이의 해는 겹치지 않는다. "
                f"x=t+({d})로 바꾸면 각 쌍의 합은 {2 * center}. 두 쌍의 중점이 같으므로 크기순 양 끝끼리 짝지을 수도 있다."
            ),
        }
    if kind == "composition_preimages":
        inputs = problem["inputs"]
        if len(inputs) != 4 or inputs != sorted(set(inputs)):
            raise ValueError("서로 다른 네 입력값을 작은 것부터 확인해야 합니다.")
        first, second, third, fourth = inputs
        linear = -(first + fourth)
        if second + third != -linear:
            raise ValueError("같은 중간 출력을 주는 두 입력쌍의 합이 다릅니다.")
        # If f(x) = x² + bx + c, the product of the two inputs giving u is c - u.
        # The outer quadratic gives u + v = 2H, which determines c without its scale.
        constant = Fraction(2 * problem["outer_axis"] + first * fourth + second * third, 2)
        zeros = [constant - second * third, constant - first * fourth]
        minimum = constant - Fraction(linear**2, 4)
        return {
            "answer": str(minimum),
            "root_count": 4,
            "outer_zeros": [str(z) for z in zeros],
            "method": "두 이차방정식의 근과 계수의 관계",
            "proof": (
                "f(x)=x²+bx+c로 두자. g(f(x))=0인 네 입력은 g의 두 영점에 두 개씩 대응한다. "
                f"두 쌍의 합이 모두 -b이므로 양 끝과 가운데가 각각 짝을 이루고 b={linear}이다. "
                f"두 영점 u,v에서 c-u={second * third}, c-v={first * fourth}이며 "
                f"u+v={2 * problem['outer_axis']}이다. 따라서 c={constant}, 최솟값은 c-b²/4={minimum}이다. "
                f"u={zeros[0]}, v={zeros[1]}로 g(t)=(t-u)(t-v)를 택하면 네 입력이 정확히 복원된다."
            ),
        }
    if kind == "folded_levels":
        m, b, total = problem["minimum"], problem["offset"], problem["sum_x"]
        if not m < b or b <= 0:
            raise ValueError("위쪽 수평선이 항상 최솟값보다 높다는 전제가 필요합니다.")
        k = b - m
        a = Fraction(total, 3)
        return {
            "answer": f"({a}, {k})",
            "root_count": 3,
            "method": "완전제곱식과 해의 개수",
            "proof": (
                f"f(x)=A(x-a)²+({m}), A>0. 두 제곱식의 우변은 {b - m}+k와 {b - m}-k이다. "
                f"첫 식의 해는 두 개이고 총 세 개이면 둘째 우변은 0. k={k}. "
                f"세 해는 a와 a±√({2 * k}/A), 합 {total}=3a. A=1을 택해도 이 조건들이 동시에 성립한다."
            ),
        }
    if kind in {"interval", "area"}:
        h, left, right = problem["axis"], problem["left"], problem["right"]
        if not left < h < right:
            raise ValueError("꼭짓점이 구간에 들어 있지 않습니다.")
        # The two candidates h ± sqrt(d) must meet the bounds separately.
        left_dist, right_dist = (h - left) ** 2, (right - h) ** 2
        greatest_d = min(left_dist - 1, right_dist if kind == "area" else right_dist - 1)
        return {
            "answer": str(max(0, greatest_d)),
            "method": "두 근의 위치",
            "proof": (
                f"서로 다른 두 근은 {h}±√d이고 d는 양의 정수다. 왼쪽 근에서 d<{left_dist}, "
                f"오른쪽 근에서 d{'≤' if kind == 'area' else '<'}{right_dist}이므로 가능한 d는 {max(0, greatest_d)}개다."
            ),
        }
    raise ValueError(f"독립 검산기가 없는 유형: {kind}")


def computer_check(prompt, model=None):
    from .intake import recognize

    spec = recognize(prompt)
    derived = blind_solve(spec) if spec is not None else None
    if model is not None:
        if not isinstance(model, dict):
            raise ValueError("verification에는 검산 방식과 근거를 지정하세요.")
        if model.get("kind") == "proof":
            text_field(model, "reason")
        else:
            exact = check_model(model)
            if derived and derived["answer"] != exact["answer"]:
                raise ValueError("발문에서 복원한 답과 선언형 검산 결과가 다릅니다.")
            derived = {**exact, "model_sha256": digest(encoded(model)),
                       **({"recognized_check": derived} if derived else {})}
    if derived:
        return {**derived, "question_sha256": digest(prompt.encode("utf8"))}
    return None


def check_authored_math(item):
    from .standards import answers_match

    if "verify_script" in item:
        raise ValueError("검산은 등록된 verification 방식과 수학 조건으로 지정하세요.")
    checked = computer_check(item["prompt"], item.get("verification"))
    if checked:
        answer = checked["answer"]
        authored = text_field(item, "answer")
        if not answers_match(answer, authored):
            raise ValueError(f"작성 답과 독립 자동 검산 결과가 다릅니다: {answer}")
    elif item["mode"] in DESIGNED and not item.get("verification"):
        raise ValueError("일반 원고에는 전수·다항식 검산 또는 독립 논증을 사용하는 이유(verification)가 필요합니다.")
    return checked


if __name__ == "__main__":
    import sys
    from pathlib import Path

    from .files import read_json, write_json

    records = []
    for item in read_json(Path(sys.argv[1])):
        result = computer_check(item["prompt"], item.get("verification"))
        if result is None:
            raise ValueError("문제 전용 자료만으로 수학적 조건을 복원할 수 없습니다.")
        records.append({"id": item["id"], **result})
    write_json(Path(sys.argv[2]), records)
