"""Evidence used to adopt, independently review and release newly designed items."""

from .standards import answers_match, split_options

PROTOCOL = 4
STANDARDS_BY_PROTOCOL = {2: "2026-11-27", 3: "2026-11-29", 4: "2026-11-29-v4"}
PROTOCOL_BY_STANDARD = {name: version for version, name in STANDARDS_BY_PROTOCOL.items()}
STANDARD = STANDARDS_BY_PROTOCOL[PROTOCOL]
DESIGNED = {"심화변형", "문항 제작"}
COURSES = {"대수", "미적분Ⅰ", "확률과 통계"}

# Sent to the solution project. The exact instructions are part of its request hash.
REVIEW_GUIDE = {
    "inferred_learning_point": "작성 의도를 열기 전에 학생이 실제로 익히는 판단을 적는다.",
    "decisive_step": "독립 풀이에서 그 판단을 꺼낸 단서와 실제 사용 단계를 짚는다.",
    "decisive_cue": "최초 풀이에서 읽은 발문 구절, 표의 행·열, 그림의 점·교점·표시 등 실제 단서를 적고 최종 회신에도 그대로 옮긴다.",
    "computation_excessive": "최단 교과 내 풀이에서도 새 판단 없이 전개·대입이 과다하게 반복되면 true. 최초 풀이에서 판정하고 최종 회신에 그대로 옮긴다.",
    "intent_aligned": "최단 교과 내 풀이에서도 목표 판단이 답을 결정하면 true. 다른 단서나 간결한 별해가 같은 판단을 사용하면 인정한다.",
    "new_judgment_present": "심화변형은 원문과 달라진 풀이 단계에서 새 판단을 확인하면 true. 수치만 바뀌면 false.",
    "intent_comparison": "최초 풀이를 기록한 뒤 원문비교를 열어 의도와 실제 판단의 대응을 설명한다.",
    "conditions": "각 핵심 조건의 발문 구절(clause)과 제거·완화 시 허용되는 후보 또는 사라지는 판단(without)을 적는다.",
    "condition_flow": "복수 핵심 조건에서 첫 결과가 다음 후보나 해석을 어떻게 바꾸는지 적는다.",
    "shortest_solution": "특수값, 선지 역산, 나열 등 가능한 경로를 시도하고 가장 짧은 정당한 풀이에서 남는 판단을 적는다.",
    "shortcut_bypasses_goal": "핵심 판단을 건너뛰어 답을 결정할 수 있으면 true로 기록하고 수정한다.",
    "option_check": "선택형은 발문을 가리고 선지만 본 결과와 역산으로 생략할 수 있는 판단을 적는다.",
    "load_balance": "새로운 사고와 반복 계산이 각각 어디에서 필요한지 판단한다.",
    "existence": "조건을 동시에 만족하는 대상의 실례나 존재 논증을 확인한다. 개수가 0이면 공집합인 근거를 적는다.",
    "unique_answer": "모든 허용 대상에서 물은 답이 확정되는 논증, 가능한 경우의 완전성 또는 극값의 달성을 확인한다.",
    "answer_determined": "문제 성립과 요구한 답의 확정성을 독립적으로 확인했을 때 true이다.",
    "boundary": "답을 바꿀 수 있는 등호, 정의역, 중복, 퇴화 등 이 문항의 경계를 확인한다.",
    "originality": "원문이나 비교 기출에서 달라진 결정적 판단과 발문·선지·해설의 완성도를 판단한다.",
    "model_alignment": "선언형 자동 검산을 썼으면 비교 자료의 정의역·조건·목표가 실제 발문과 동치인지 확인한다.",
    "issues": "미해결 결함 목록. 진도 초과, 답 불확정, 불필요한 핵심 조건, 핵심 판단을 생략하는 풀이 등은 수정 사유다. 해결됐으면 빈 목록을 쓴다.",
}


def text_field(record, key):
    value = record.get(key) if isinstance(record, dict) else None
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"비어 있지 않은 근거 문장이 필요합니다: {key}")
    return value.strip()


def texts(record, key):
    value = record.get(key) if isinstance(record, dict) else None
    if (
        not isinstance(value, list)
        or not value
        or any(not isinstance(s, str) or not s.strip() for s in value)
    ):
        raise ValueError(f"비어 있지 않은 근거 목록이 필요합니다: {key}")
    return value


def check_concepts(record, scope, *, protocol=PROTOCOL, solution=(), prompt="", judgments=()):
    concepts = texts(record, "concepts")
    if protocol >= 4:
        from .curriculum import check_evidence

        return check_evidence(record, scope, solution, prompt, judgments=judgments)
    excluded = {
        "".join(c.split()).casefold()
        for c in (scope or {}).get("forbidden_concepts", [])
    }
    for concept in concepts:
        if "".join(concept.split()).casefold() in excluded:
            raise ValueError(f"지정한 시험 진도 밖의 개념입니다: {concept}")
    return []


def check_declared(source, variant, scope=None, *, protocol=PROTOCOL):
    scope = scope or {}
    if (scope.get("courses") and source["course"] not in scope["courses"]) or (
        scope.get("units") and source["unit"] not in scope["units"]
    ):
        raise ValueError("문항이 지정한 시험 범위를 벗어났습니다.")
    audit = variant.get("curriculum_check")
    if (
        not isinstance(audit, dict)
        or audit.get("in_scope") is not True
        or any(text_field(audit, k) != source[k] for k in ("course", "unit"))
    ):
        raise ValueError(
            "원문 또는 지정한 교과과정과 일치하는 curriculum_check가 필요합니다."
        )
    solution = texts(variant, "solution") if protocol >= 4 and "solution" in variant else ()
    judgments = ()
    if protocol >= 4 and isinstance(variant.get("design"), dict):
        judgments = (("작성자가 확인한 최단 풀이", text_field(variant["design"], "shortest_solution")),)
    warnings = check_concepts(audit, scope, protocol=protocol, solution=solution,
                              prompt=variant.get("prompt", ""), judgments=judgments)
    text_field(audit, "scope_reason")
    mode = variant["mode"]
    if mode in DESIGNED:
        difficulty = variant.get("difficulty_check")
        text_field(difficulty, "reason")
        if mode == "심화변형" and difficulty.get("relation") not in {"동등", "상승"}:
            raise ValueError("심화변형의 난도 하한은 원문과 동등입니다.")
        if mode == "문항 제작" and (
            source["course"] not in COURSES
            or type(difficulty.get("level")) is not int
            or difficulty["level"] not in (4, 5)
        ):
            raise ValueError("창작은 대수·미적분Ⅰ·확률과 통계의 난도 4·5만 지원합니다.")
    return warnings


def check_design(item):
    text_field(item, "learning_point")
    steps = texts(item, "solution")
    if item["mode"] not in DESIGNED:
        return
    design = item.get("design")
    body, options = split_options(item["prompt"])

    def cited_step(entry, key):
        clause = text_field(entry, key)
        if clause not in body:
            raise ValueError(f"발문에 실제로 있는 단서 구절을 인용하세요: {clause}")
        step = entry.get("step")
        if type(step) is not int or not 1 <= step <= len(steps):
            raise ValueError(f"단서가 쓰이는 풀이 단계 번호를 확인하세요: {clause}")
        return clause

    cited_step(design, "cue")
    if item["mode"] == "심화변형":
        text_field(design, "source_unit_focus")
    conditions = design.get("conditions")
    if not isinstance(conditions, list) or not conditions:
        raise ValueError("수학적 역할을 확인할 핵심 조건 목록이 필요합니다.")
    clauses = set()
    for condition in conditions:
        clause = cited_step(condition, "clause")
        if clause in clauses:
            raise ValueError("같은 핵심 조건을 두 번 지정했습니다.")
        clauses.add(clause)
        text_field(condition, "without")
    if len(clauses) > 1:
        text_field(design, "condition_flow")
    for key in (
        "shortest_solution",
        "load_balance",
        "existence",
        "unique_answer",
        "boundary",
        "originality",
    ):
        text_field(design, key)
    if options:
        text_field(design, "option_reason")


def check_first_judgment(row):
    text_field(row, "decisive_cue")
    if type(row.get("computation_excessive")) is not bool:
        raise ValueError("최초 풀이의 computation_excessive에는 참 또는 거짓이 필요합니다.")


def check_read_answer(row, answer, question_sha256):
    if row.get("question_sha256") != question_sha256 or not answers_match(row.get("answer"), answer):
        raise ValueError("최초 풀이의 답 또는 발문 지문이 작성본과 다릅니다.")


def check_reader_judgment(mode, review, first=None):
    """Use the same reader decisions in editorial adoption, Solve and batch delivery."""
    check_first_judgment(review)
    if first is not None:
        check_first_judgment(first)
        if any(first[key] != review[key] for key in ("decisive_cue", "computation_excessive")):
            raise ValueError("최초 풀이의 결정적 단서와 반복 계산 판정을 바꿀 수 없습니다.")
    if review.get("intent_aligned") is not True:
        raise ValueError("intent_aligned: 최단 교과 내 풀이에서 목표 판단이 답을 결정해야 합니다.")
    if review["computation_excessive"]:
        raise ValueError("computation_excessive: 새 판단 없이 반복되는 계산을 줄여야 합니다.")
    if mode == "심화변형" and review.get("new_judgment_present") is not True:
        raise ValueError("new_judgment_present: 원문과 달라진 단계에서 새 판단을 확인하세요.")


def check_review(item, review, *, protocol=PROTOCOL, first=None):
    if item["mode"] not in DESIGNED:
        return
    design = item["design"]
    for key in (
        "inferred_learning_point",
        "decisive_step",
        "intent_comparison",
        "shortest_solution",
        "load_balance",
        "existence",
        "unique_answer",
        "boundary",
        "originality",
    ):
        text_field(review, key)
    if protocol >= 4:
        check_reader_judgment(item["mode"], review, first)
    if item["mode"] == "심화변형" and protocol >= 3:
        text_field(review, "main_unit")
        text_field(review, "unit_comparison")
        if review.get("source_unit_is_central") is not True:
            raise ValueError("심화변형의 실제 풀이에서 원문 출제 단원이 주평가 대상이어야 합니다.")
    effects = review.get("conditions")
    if not isinstance(effects, list) or not effects:
        raise ValueError("독자가 확인한 조건 제거 결과가 필요합니다.")
    clauses = []
    for effect in effects:
        clauses.append(text_field(effect, "clause"))
        text_field(effect, "without")
    if sorted(clauses) != sorted(c["clause"].strip() for c in design["conditions"]):
        raise ValueError("모든 핵심 조건에서 제거·완화의 결과를 확인하세요.")
    if len(clauses) > 1:
        text_field(review, "condition_flow")
    if item.get("choice_label"):
        text_field(review, "option_check")
    if (item.get("verification") or {}).get("kind") in {"finite", "polynomial"}:
        text_field(review, "model_alignment")
    if (
        review.get("shortcut_bypasses_goal") is not False
        or review.get("answer_determined") is not True
    ):
        raise ValueError("핵심 판단의 우회 또는 정답의 확정성을 다시 확인하세요.")
    if review.get("issues") != []:
        raise ValueError(
            f"품질 검토에서 해결할 사항이 있습니다: {review.get('issues')}"
        )


def review_instructions(modes):
    guide = {
        "기준": STANDARD,
        "공통": "발문·도판만으로 먼저 풀이한다. assessment에 course, unit, in_scope, 실제 concepts, scope_reason을 쓴다. 성취기준을 지정했으면 직접 평가한 achievement_standards를 쓴다. 원문비교의 warnings를 확인하고 실제 사용한 풀이를 근거로 판단한다.",
    }
    if "숫자변형" in modes:
        guide["숫자변형"] = (
            "assessment.learning_point에 다시 연습한 판단과 사용 단계를 적는다."
        )
    if DESIGNED.intersection(modes):
        guide["quality_review"] = REVIEW_GUIDE
        guide["최초풀이.json"] = (
            "독자가 출제 의도를 보기 전에 project, request_sha256, reviewer, items를 반환한다. "
            "심화·창작 문항마다 id, question_sha256, answer, 선택형 choice_label, inferred_learning_point, "
            "decisive_step, decisive_cue, shortest_solution, computation_excessive 및 창작 difficulty_level을 기록한다."
        )
        guide["비교"] = (
            "dispatch로 최초 풀이를 접수한 뒤 원문비교.json을 열어 대조한다. quality_review는 최종 assessment 안에 둔다."
        )
    if "심화변형" in modes:
        guide["심화변형"] = (
            "최초풀이에서 실제 결정적 판단으로 판정한 구체적인 주평가 단원을 main_unit에 적는다. "
            "원문을 대조한 다음 quality_review에 같은 main_unit, 원문과 최단풀이의 핵심 단계가 어떻게 "
            "대응하는지 unit_comparison, 원문 출제 단원이 주평가 대상인지 source_unit_is_central을 적는다. "
            "동일한 소재나 선수 개념만 남으면 false로 판정하여 다시 설계한다. "
            "assessment에 listing_only, difficulty_relation(동등·상승), difficulty_reason을 기록한다."
        )
    if "문항 제작" in modes:
        guide["문항 제작"] = (
            "원문의 아이디어나 풀이 논리만 차용해 다른 단원으로 창작할 수 있다. 새 주평가 단원과 수능 범위로 "
            "검토하고, 목표 등급을 보기 전에 독립 난도 difficulty_level을 기록한 뒤 기출과 대조한다."
        )
    return guide
