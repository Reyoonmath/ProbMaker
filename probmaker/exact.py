"""Two checked mathematical models for independently recomputing a manuscript answer."""

import ast
import itertools
import math
import operator
import re
from fractions import Fraction

from .quality import text_field

ARITHMETIC = {
    ast.Add: operator.add,
    ast.Sub: operator.sub,
    ast.Mult: operator.mul,
    ast.Div: Fraction,
    ast.Mod: operator.mod,
    ast.FloorDiv: operator.floordiv,
}
RELATIONS = {
    ast.Eq: operator.eq,
    ast.NotEq: operator.ne,
    ast.Lt: operator.lt,
    ast.LtE: operator.le,
    ast.Gt: operator.gt,
    ast.GtE: operator.ge,
}
MAX_CASES = 100_000


def rational(value):
    if (
        type(value) is int
        or (isinstance(value, str) and re.fullmatch(r"-?\d+(?:/[1-9]\d*)?", value))
    ) and len(str(value)) <= 100:
        return Fraction(value)
    raise ValueError(f"검산 수치는 정수 또는 정확한 유리수여야 합니다: {value}")


def expression(source, variables, *, predicate=False, observe=None):
    """Compile only the documented arithmetic and comparisons, with no executable Python input."""
    if not isinstance(source, str) or not source.strip() or len(source) > 256:
        raise ValueError("검산식은 256자 이내의 산술식입니다.")
    try:
        tree = ast.parse(source.strip(), mode="eval").body
    except (SyntaxError, ValueError) as e:
        raise ValueError(f"검산식 문법을 확인하세요: {source}") from e
    if sum(1 for _ in ast.walk(tree)) > 80:
        raise ValueError("검산식이 너무 깁니다.")

    def scalar(node):
        term = compile_term(node)
        return (lambda env: observe(term(env))) if observe else term

    def compile_term(node):
        if isinstance(node, ast.Name) and node.id in variables:
            return operator.itemgetter(node.id)
        if isinstance(node, ast.Constant) and type(node.value) is int:
            number = rational(node.value)
            return lambda env: number
        if isinstance(node, ast.UnaryOp) and type(node.op) in (ast.UAdd, ast.USub):
            sign = -1 if isinstance(node.op, ast.USub) else 1
            operand = scalar(node.operand)
            return lambda env: sign * operand(env)
        if isinstance(node, ast.BinOp):
            left = scalar(node.left)
            if isinstance(node.op, ast.Pow):
                exponent = scalar(node.right)

                def raise_power(env):
                    power = Fraction(exponent(env))
                    if power.denominator != 1 or not 0 <= power <= 256:
                        raise ValueError("검산 지수는 0~256의 정수여야 합니다.")
                    base = Fraction(left(env))
                    if (
                        max(base.numerator.bit_length(), base.denominator.bit_length())
                        * int(power)
                        > 8192
                    ):
                        raise ValueError("검산식의 거듭제곱 범위를 넘었습니다.")
                    return base ** int(power)

                return raise_power
            op = ARITHMETIC.get(type(node.op))
            if op:
                right = scalar(node.right)
                return lambda env: op(left(env), right(env))
        raise ValueError(
            f"등록된 산술 연산과 정의한 변수만 사용할 수 있습니다: {source}"
        )

    if not predicate:
        return scalar(tree)
    if not isinstance(tree, ast.Compare) or any(
        type(op) not in RELATIONS for op in tree.ops
    ):
        raise ValueError(
            f"각 검산 조건에는 하나의 비교 또는 연쇄 부등식을 쓰세요: {source}"
        )
    terms = [scalar(term) for term in (tree.left, *tree.comparators)]
    comparisons = [RELATIONS[type(op)] for op in tree.ops]

    def compare(env):
        left = terms[0](env)
        for op, term in zip(comparisons, terms[1:]):
            right = term(env)
            if not op(left, right):
                return False
            left = right
        return True

    return compare


def integer_domain(model):
    domains = model.get("domains")
    if not isinstance(domains, dict) or not 1 <= len(domains) <= 8:
        raise ValueError("전수 검산할 정수 변수와 양 끝값을 지정하세요.")
    ranges = []
    for name, bounds in domains.items():
        if (
            not re.fullmatch(r"[a-z][a-z0-9_]*", name)
            or not isinstance(bounds, list)
            or len(bounds) != 2
            or any(type(x) is not int or x.bit_length() > 256 for x in bounds)
            or bounds[0] > bounds[1]
        ):
            raise ValueError("각 정수 변수의 닫힌 범위를 확인하세요.")
        ranges.append(range(bounds[0], bounds[1] + 1))
    if math.prod(r.stop - r.start for r in ranges) > MAX_CASES:
        raise ValueError(
            f"전수 검산 한도는 {MAX_CASES}가지입니다. 수학적으로 범위를 좁혀 주세요."
        )
    names = list(domains)
    return names, (
        dict(zip(names, map(Fraction, values))) for values in itertools.product(*ranges)
    )


def polynomial_domain(model, observe=None):
    raw, candidates = model.get("coefficients"), model.get("roots")
    if (
        not isinstance(raw, list)
        or not 2 <= len(raw) <= 33
        or not isinstance(candidates, list)
        or len(candidates) != len(raw) - 1
    ):
        raise ValueError(
            "다항식의 내림차순 계수와 중복도를 포함한 모든 유리근 후보가 필요합니다."
        )
    coefficients, roots = list(map(rational, raw)), list(map(rational, candidates))
    if observe:
        for value in (*coefficients, *roots):
            observe(value)
    if coefficients[0] == 0:
        raise ValueError("다항식의 최고차항 계수는 0일 수 없습니다.")
    for root in roots:
        quotient = [coefficients[0]]
        for coefficient in coefficients[1:]:
            product = root * quotient[-1]
            quotient.append(coefficient + product)
            if observe:
                observe(product)
                observe(quotient[-1])
        if quotient.pop() != 0:
            raise ValueError(f"원 다항식의 인수로 확인되지 않은 후보입니다: {root}")
        coefficients = quotient
    return ["x"], ({"x": root} for root in sorted(set(roots)))


def check_model(model, *, measure_denominators=False):
    if not isinstance(model, dict) or model.get("kind") not in ("finite", "polynomial"):
        raise ValueError("등록된 검산 유형은 finite와 polynomial입니다.")
    basis = text_field(model, "bounds_reason")
    largest_denominator = 1

    def measure(value):
        nonlocal largest_denominator
        largest_denominator = max(largest_denominator, value.denominator)
        return value

    observe = measure if measure_denominators else None
    names, domain = (
        integer_domain(model) if model["kind"] == "finite" else polynomial_domain(model, observe)
    )
    conditions = model.get("conditions")
    if not isinstance(conditions, list) or len(conditions) > 24:
        raise ValueError("검산할 원조건을 목록으로 지정하세요.")
    predicates = [expression(c, names, predicate=True, observe=observe) for c in conditions]
    ablate = model.get("ablate", [])
    if (
        not isinstance(ablate, list)
        or any(type(i) is not int or not 1 <= i <= len(conditions) for i in ablate)
        or len(set(ablate)) != len(ablate)
    ):
        raise ValueError("제거 검산에는 1부터 세는 서로 다른 원조건 번호를 지정하세요.")
    effects = {
        i: {"condition": conditions[i - 1], "additional_cases": 0} for i in ablate
    }
    target = expression(model.get("target"), names, observe=observe)
    operation = model.get("aggregate")
    if operation not in (
        "count_cases",
        "count_values",
        "sum_values",
        "min",
        "max",
        "invariant",
    ):
        raise ValueError("검산할 목표값의 집계 방식을 확인하세요.")
    visited = accepted = 0
    values, examples = set(), []
    for env in domain:
        visited += 1
        try:
            failed = next((i for i, p in enumerate(predicates, 1) if not p(env)), None)
            if failed is not None:
                if failed in effects and all(p(env) for p in predicates[failed:]):
                    effect = effects[failed]
                    effect["additional_cases"] += 1
                    if "witness" not in effect:
                        effect["witness"] = {k: str(v) for k, v in env.items()}
                continue
            value = Fraction(target(env))
        except ZeroDivisionError as e:
            raise ValueError(
                "검산 정의역에 분모가 0인 경우가 있습니다. 정의역 조건을 먼저 명시하세요."
            ) from e
        accepted += 1
        if len(examples) < 2:
            examples.append({k: str(v) for k, v in env.items()})
        if operation == "invariant" and values and value not in values:
            raise ValueError(
                f"목표값이 일정하지 않습니다. {examples[0]}와 {env}에서 값이 다릅니다."
            )
        values.add(value)
    if operation == "count_cases":
        answer = accepted
    elif operation == "count_values":
        answer = len(values)
    elif operation == "sum_values":
        answer = sum(values)
    else:
        if not values:
            raise ValueError(
                "모든 조건을 만족하는 대상이 없어 목표값이 정해지지 않습니다."
            )
        answer = max(values) if operation == "max" else min(values)
    return {
        "answer": str(answer),
        "method": model["kind"],
        "examined": visited,
        "admissible": accepted,
        "distinct_values": len(values),
        "witnesses": examples,
        "bounds_reason": basis,
        **({"max_denominator": largest_denominator} if measure_denominators else {}),
        **({"ablation": list(effects.values())} if effects else {}),
        "proof": "선언한 범위 전체에서 원조건과 목표값을 정확한 유리수 연산으로 검산했다.",
    }
