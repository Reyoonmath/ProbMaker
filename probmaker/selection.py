"""Compare source-bound mathematical plans before a full manuscript exists."""

import re

from .curriculum import check_evidence, normalized
from .files import digest, encoded
from .maths import (
    generated_evidence,
    plan_variant,
    publication_text,
    recipe_curriculum,
    solution,
    source_analysis,
)
from .quality import check_declared, check_design, check_review, text_field, texts


def reading_hash(item):
    return digest(encoded([item["prompt"], item.get("visual", "")]))


def topic_key(text):
    name = normalized(text)
    return {"함수의합성": "합성함수", "전단사함수": "일대일대응", "일대일대응함수": "일대일대응"}.get(
        name, name
    )


def repeats_source(judgment, steps):
    def without_numbers(line):
        return re.sub(r"[+−-]?\d+(?:\.\d+)?", "#", normalized(line))

    numeric_only = r"(?:원문(?:의)?|같은식의)?(?:숫자|수치|계수|상수|대입횟수)(?:들)?만(?:을)?(?:바꾼다|바꾼것이다|달리한다|변경한다|늘린다)[.!]?"
    return re.fullmatch(numeric_only, normalized(judgment)) is not None or without_numbers(judgment) in {
        without_numbers(s) for s in steps
    }


def plan_index(packet, items, *, importing=False):
    """Keep the original reading binding across later adoption of an authored draft."""
    if (
        not isinstance(packet, dict)
        or not isinstance(packet.get("items"), list)
        or any(not isinstance(row, dict) for row in packet["items"])
    ):
        raise ValueError("주제안에는 원문별 items 목록이 필요합니다.")
    current = {item["id"]: item for item in items}
    index = {}
    for row in packet["items"]:
        key = text_field(row, "id")
        if key in index:
            raise ValueError(f"주제안에 같은 원문이 두 번 있습니다: {key}")
        fingerprint = text_field(row, "reading_sha256")
        if importing and (key not in current or reading_hash(current[key]) != fingerprint):
            raise ValueError(f"주제안과 접수한 원문·도판 판독 지문이 다릅니다: {key}")
        for field in ("course", "unit", "topic"):
            text_field(row, field)
        if "group" in row:
            text_field(row, "group")
        for field in ("difficulty", "centrality", "potential"):
            if field in row:
                score = row[field]
                if (
                    not isinstance(score, list)
                    or len(score) != 2
                    or type(score[0]) is not int
                    or not 1 <= score[0] <= 5
                    or not isinstance(score[1], str)
                    or not score[1].strip()
                ):
                    raise ValueError(f"{field}에는 1~5점과 원문 풀이 근거가 필요합니다.")
        texts(row, "solution")
        texts(row, "concepts")
        if "source_issue" in row:
            text_field(row, "source_issue")
        directions = row.get("directions")
        if not isinstance(directions, list) or any(not isinstance(p, dict) for p in directions):
            raise ValueError("directions에 이 원문의 변형 방향 목록을 적으세요.")
        keys, draft_hashes = set(), set()
        for plan in directions:
            code = text_field(plan, "key")
            if {"build", "priority", "reviewed_central", "status", "warnings"} & plan.keys():
                raise ValueError("주제안에 제작 경로나 선별 결과를 지정할 수 없습니다.")
            if code in keys:
                raise ValueError(f"같은 원문의 방향 식별자가 중복됩니다: {key} · {code}")
            keys.add(code)
            text_field(plan, "title")
            for field in (
                "topic",
                "source_use",
                "new_judgment",
                "shortest_solution",
                "necessity",
                "alternative_check",
                "objection",
                "change_kind",
                "variant_prompt_sha256",
            ):
                if field in plan:
                    text_field(plan, field)
            if "concepts" in plan:
                texts(plan, "concepts")
            if "solution" in plan:
                texts(plan, "solution")
            if sha := plan.get("variant_prompt_sha256"):
                if not re.fullmatch("[0-9a-f]{64}", sha) or sha in draft_hashes:
                    raise ValueError(f"{key} · {code}의 발문 지문이 잘못되었거나 중복됩니다.")
                draft_hashes.add(sha)
            if plan.get("source_step") is not None and (
                type(plan["source_step"]) is not int or not 1 <= plan["source_step"] <= len(row["solution"])
            ):
                raise ValueError(f"원문 풀이의 1부터 센 단계 번호를 확인하세요: {key} · {code}")
        index[key] = row
    return index


def teaching_profile(item, plan=None):
    authored, spec = item.get("editorial"), item.get("spec")
    if authored:
        profile = {
            k: authored[k]
            for k in ("course", "unit", "group", "idea", "difficulty", "centrality", "potential")
        }
        if spec:
            profile["topic"] = source_analysis(spec)["topic"]
    elif spec:
        profile = source_analysis(spec)
    elif plan:
        profile = {
            "course": plan["course"],
            "unit": plan["unit"],
            "idea": plan["solution"][0],
            "group": plan.get("group") or plan["topic"],
            **{key: plan.get(key) for key in ("difficulty", "centrality", "potential")},
        }
    else:
        return None
    if plan:
        if (profile["course"], profile["unit"]) != (plan["course"], plan["unit"]):
            raise ValueError(f"{item['ref']}번 주제안의 과목·단원이 등록된 원문과 다릅니다.")
        known_topic = (authored or {}).get("topic") or profile.get("topic")
        if known_topic and topic_key(known_topic) != topic_key(plan["topic"]):
            raise ValueError(f"{item['ref']}번 주제안의 주평가 단원이 원문 분석과 다릅니다.")
        profile["topic"] = known_topic or plan["topic"]
    elif authored and authored.get("topic"):
        profile["topic"] = authored["topic"]
    return profile


def source_scope(item, profile, plan, scope):
    """Read source evidence independently of the concepts used by a proposed variant."""
    authored = item.get("editorial", {})
    spec = item.get("spec")
    audits = [recipe_curriculum(spec)] if spec else []
    steps = list(solution(spec)[1]) if spec else []
    if authored:
        audits.extend(
            [
                authored.get("curriculum_check", {}),
                authored.get("reviews", {}).get("original", {}).get("curriculum_check", {}),
            ]
        )
        steps.extend(authored["solution"])
    if plan:
        audits.append(plan)
        steps.extend(plan["solution"])
    concepts = [term for a in audits for term in a.get("concepts", [])]
    if profile.get("topic"):
        concepts.append(profile["topic"])
    constrained = (
        scope.get("through_topics")
        or scope.get("forbidden_concepts")
        or any(s.strip().endswith("까지") for s in scope.get("standards", []))
    )
    if constrained and not concepts:
        raise ValueError("원문 필수 개념을 확인할 수 없습니다. 원문 풀이와 소단원을 주제안에 기록하세요.")
    audit = {
        "course": profile["course"],
        "unit": profile["unit"],
        "concepts": list(dict.fromkeys(concepts)),
        "achievement_standards": sorted({v for a in audits for v in a.get("achievement_standards", [])}),
    }
    return check_evidence(audit, scope, list(dict.fromkeys(steps)), item["prompt"])


def option_scope(course, unit, audit, steps, prompt, scope, judgments=()):
    if (
        audit.get("in_scope") is False
        or audit.get("course", course) != course
        or audit.get("unit", unit) != unit
    ):
        raise ValueError("원문과 변형의 과목·단원이 다릅니다.")
    return check_evidence(
        {**audit, "course": course, "unit": unit}, scope, steps, prompt, judgments=judgments
    )


def judge(plan, topic, steps, scope, course, unit):
    """A topic name alone does not establish that the original judgment survives."""
    row = {**plan, "priority": 0, "status": "보류", "warnings": []}
    candidate_topic = plan.get("topic", "")
    concepts = list(
        dict.fromkeys([*plan.get("concepts", []), *([candidate_topic] if candidate_topic else [])])
    )
    try:
        row["warnings"] = option_scope(
            course,
            unit,
            {**plan, "concepts": concepts},
            plan.get("solution", []),
            plan.get("prompt", ""),
            scope,
            [
                (name, plan.get(key, ""))
                for name, key in (
                    ("후보 최단 풀이", "shortest_solution"),
                    ("원문 판단의 쓰임", "source_use"),
                    ("후보의 새 판단", "new_judgment"),
                )
            ],
        )
    except ValueError as exc:
        row.update(status="범위 제외", reason=str(exc))
        return row
    if plan.get("objection"):
        row["reason"] = plan["objection"]
    elif topic and candidate_topic and topic_key(topic) != topic_key(candidate_topic):
        row["reason"] = f"원문은 ‘{topic}’을 묻고, 이 안에서는 ‘{candidate_topic}’이 답을 결정한다."
    elif not plan.get("reviewed_central") and (
        not candidate_topic or not topic or topic_key(topic) == topic_key(unit)
    ):
        row["reason"] = "최단 풀이에서 답을 정하는 원문 소단원을 확인해야 한다."
    elif (
        not plan.get("source_use")
        or type(plan.get("source_step")) is not int
        or not 1 <= plan["source_step"] <= len(steps)
    ):
        row["reason"] = "최단 풀이에서 원문의 어느 판단을 다시 써야 하는지 확인해야 한다."
    elif not plan.get("concepts"):
        row["reason"] = "후보 풀이에 필수인 교과 개념을 확인해야 한다."
    elif not plan.get("new_judgment") or not plan.get("shortest_solution"):
        row["reason"] = "새로 필요한 판단과 이를 쓰는 최단 풀이를 확인해야 한다."
    elif (
        plan.get("change_kind") in {"수치 변경", "반복 계산", "조건 재진술"}
        or repeats_source(plan["new_judgment"], steps)
        or topic_key(plan["new_judgment"]) == topic_key(candidate_topic)
    ):
        row["reason"] = "원문 풀이와 같은 판단만 기록되어 있다."
    else:
        alternate = normalized(plan.get("alternative_check", ""))
        checked = alternate and alternate != normalized(plan["shortest_solution"])
        row["priority"] = 2 if plan.get("necessity") and checked else 1
        row["status"] = "우선" if row["priority"] == 2 else "후보"
        row["reason"] = plan["new_judgment"]
    return row


def manuscript_option(variant, review, steps, topic, key, title, build):
    design = variant.get("design", {})
    links = variant.get("step_links", [])
    linked = next(
        (
            a
            for a, b in links
            if type(a) is int
            and type(b) is int
            and 1 <= a <= len(steps)
            and 1 <= b <= len(variant.get("solution", []))
        ),
        None,
    )
    audit = variant.get("curriculum_check", {})
    central = review.get("source_unit_is_central")
    objection = ""
    if (
        central is False
        or review.get("intent_aligned") is False
        or review.get("shortcut_bypasses_goal") is True
    ):
        objection = (
            review.get("unit_comparison")
            or review.get("intent_comparison")
            or "최단 풀이가 목표 판단을 우회한다."
        )
    elif review.get("new_judgment_present") is False or review.get("computation_excessive") is True:
        objection = review.get("load_balance") or "새 판단 없이 수치나 반복 계산만 달라진다."
    elif review.get("issues"):
        objection = " · ".join(map(str, review["issues"]))
    elif variant.get("difficulty_check", {}).get("relation") == "하락":
        objection = "원문보다 난도가 낮다."
    conditions = design.get("conditions") or []
    return {
        **audit,
        "key": key,
        "title": title,
        "build": build,
        "source_step": linked,
        "topic": audit.get("topic")
        or variant.get("topic")
        or (topic if central is True or design.get("source_unit_focus") else ""),
        "source_use": design.get("source_unit_focus")
        or review.get("unit_comparison")
        or (steps[linked - 1] if linked else ""),
        "new_judgment": design.get("originality") or variant.get("difference", ""),
        "shortest_solution": review.get("shortest_solution") or design.get("shortest_solution", ""),
        "solution": variant.get("solution", []),
        "prompt": variant.get("prompt", ""),
        "necessity": next((c["without"] for c in conditions if c.get("without")), ""),
        "alternative_check": review.get("intent_comparison", ""),
        "reviewed_central": central is True,
        "objection": objection,
    }


def candidates(item, profile, planning, scope):
    course, unit = profile["course"], profile["unit"]
    authored, spec = item.get("editorial"), item.get("spec")
    topic = profile.get("topic", "")
    proposals = {p["key"]: p for p in (planning or {}).get("directions", [])}
    by_prompt = {
        p["variant_prompt_sha256"]: k for k, p in proposals.items() if p.get("variant_prompt_sha256")
    }
    planned = {
        key: judge(p, topic, planning["solution"], scope, course, unit) for key, p in proposals.items()
    }
    options, linked_keys, numeric, numeric_reasons = [], set(), [], []
    if authored:
        steps = authored["solution"]
        for n, variant in enumerate(authored["variants"], 1):
            if variant["mode"] == "숫자변형":
                try:
                    check_declared(profile, variant, scope)
                    numeric.append(n)
                except ValueError as exc:
                    numeric_reasons.append(str(exc))
                continue
            evidence = authored.get("reviews", {}).get(f"q{n}", {})
            review = evidence.get("quality_review") or evidence.get("assessment", {}).get(
                "quality_review", {}
            )
            default_key = f"원고-{n}"
            key = variant.get("plan_id") or by_prompt.get(digest(variant["prompt"].encode()))
            if key is None and default_key in planned:
                key = default_key
            analysis = manuscript_option(
                variant, review, steps, topic, key or default_key, variant["direction"], ["editorial", n]
            )
            if key in planned:
                linked_keys.add(key)
                card = planned[key]
                analysis["topic"] = (
                    variant.get("curriculum_check", {}).get("topic")
                    or variant.get("topic")
                    or card.get("topic", "")
                )
                if not card["priority"]:
                    options.append(card)
                    continue
                for field in ("shortest_solution", "new_judgment", "necessity", "alternative_check"):
                    if not analysis.get(field):
                        analysis[field] = card.get(field, "")
            elif key:
                analysis["objection"] = "연결한 출제 방향의 현재 원문 판본을 확인해야 한다."
            result = judge(analysis, topic, steps, scope, course, unit)
            if key in planned and result["priority"]:
                result["priority"] = max(result["priority"], planned[key]["priority"])
                result["status"] = "우선" if result["priority"] == 2 else "후보"
            if result["priority"]:
                try:
                    check_declared(profile, variant, scope)
                    check_design(variant)
                    check_review(variant, review)
                except ValueError as exc:
                    result.pop("build", None)
                    result["build_note"] = str(exc)
            options.append(result)
    if spec:
        steps = solution(spec)[1]
        numeric_recipe = plan_variant(spec, "숫자변형", 1) if not authored else None
        if numeric_recipe:
            numeric_spec = numeric_recipe[0]
            try:
                option_scope(
                    course,
                    unit,
                    recipe_curriculum(numeric_spec),
                    solution(numeric_spec)[1],
                    publication_text(numeric_spec),
                    scope,
                )
                numeric.append(1)
            except ValueError as exc:
                numeric_reasons.append(str(exc))
        ordinal = 1
        while recipe := plan_variant(spec, "심화변형", ordinal):
            new_spec, title, difference = recipe
            evidence = generated_evidence(new_spec, "심화변형", False)
            design = evidence["design"]
            option = {
                **evidence["curriculum_check"],
                "key": new_spec["family"],
                "title": title,
                "build": ["recipe", ordinal],
                "topic": source_analysis(new_spec)["topic"],
                "source_step": 1 if spec["family"] == "composition" else 2,
                "source_use": design["source_unit_focus"],
                "new_judgment": difference,
                "shortest_solution": design["shortest_solution"],
                "solution": solution(new_spec)[1],
                "prompt": publication_text(new_spec),
                "necessity": design["conditions"][-1]["without"],
                "alternative_check": {
                    "composition_preimages": "두 입력쌍에서 근과 계수의 관계로 두 출력 높이를 나타내도, 바깥 영점의 합을 사용해야 안쪽 함수의 상수항이 정해진다.",
                    "composition_zero": "같은 영점 z에 배정된 입력 u,v에서 안쪽 함수의 상수항은 z+uv이다. 어느 쌍이 z에 대응하는지를 달리하면 두 상수항이 모두 가능하다.",
                    "area": "넓이를 높이로 그린 포물선에서 바깥 끝의 함수값을 비교해도 좁은 쪽 끝이 닫혀 있고 꼭짓점에서는 두 길이가 하나로 합쳐짐을 확인해야 한다.",
                    "root_gap": "두 끝점에서 이차식의 부호를 검사하면 k의 열린 하한을 얻고, 판별식이 요구된 최소 간격의 제곱 이상이어야 k의 닫힌 상한이 생긴다.",
                }[new_spec["family"]],
            }
            key = by_prompt.get(digest(option["prompt"].encode()), option["key"])
            if key in planned:
                linked_keys.add(key)
                card = planned[key]
                if not card["priority"]:
                    options.append(card)
                    ordinal += 1
                    continue
                option["key"] = key
            options.append(judge(option, topic, steps, scope, course, unit))
            ordinal += 1
    options.extend(p for k, p in planned.items() if k not in linked_keys)
    declared_order = {key: n for n, key in enumerate(proposals)}
    options.sort(key=lambda row: (-row["priority"], declared_order.get(row["key"], len(proposals))))
    return options, numeric, numeric_reasons
