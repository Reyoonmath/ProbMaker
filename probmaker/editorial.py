"""Register new text-and-equation item types without adding a Python generator."""

from __future__ import annotations

import re
from pathlib import Path

from .curriculum import bind_scope
from .files import digest, encoded, read_json, write_json
from .intake import compact
from .maths import source_analysis
from .phrasebook import refresh
from .quality import (
    PROTOCOL_BY_STANDARD,
    STANDARD,
    check_declared,
    check_design,
    check_review,
    text_field,
    texts,
)
from .standards import answers_match, check_item
from .verify import check_authored_math

MODES = {"숫자변형", "심화변형"}


def check_step_links(variant, base_steps):
    links = variant.get("step_links")
    if not isinstance(links, list) or not links or any(
        not isinstance(pair, list) or len(pair) != 2 or any(type(i) is not int for i in pair)
        or not 1 <= pair[0] <= len(base_steps) or not 1 <= pair[1] <= len(variant["solution"])
        for pair in links
    ):
        raise ValueError("원문과 변형에서 대응하는 풀이 단계 번호가 필요합니다.")


def stage(job, item, path: Path):
    draft = read_json(path)
    if not isinstance(draft, dict) or "variants" not in draft:
        raise ValueError("출제 원고와 variants 목록이 필요합니다.")
    if not item["prompt"].strip() or item.get("scan"):
        raise ValueError("원문 발문·도판을 대조한 판독본을 먼저 등록하세요.")
    if draft.get("source_sha256") != item["source_sha256"] or draft.get("prompt_sha256") != digest(
        item["prompt"].encode()
    ):
        raise ValueError("작성 원고가 접수한 문항에 결속되지 않았습니다.")
    for key in ("author", "course", "unit", "group", "idea", "answer"):
        text_field(draft, key)
    if item.get("spec"):
        profile = source_analysis(item["spec"])
        if any(profile[key] != draft[key] for key in ("course", "unit")):
            raise ValueError("등록 유형 원문의 과목·단원과 작성 원고의 진도가 다릅니다.")
    base_steps = texts(draft, "solution")
    for key in ("difficulty", "centrality", "potential"):
        score = draft.get(key)
        if (
            not isinstance(score, list)
            or len(score) != 2
            or type(score[0]) is not int
            or not 1 <= score[0] <= 5
            or not isinstance(score[1], str)
            or not score[1].strip()
        ):
            raise ValueError(f"{key}에는 1~5점과 실제 풀이 근거가 필요합니다.")
    candidates = draft.get("variants")
    if not isinstance(candidates, list) or any(not isinstance(v, dict) for v in candidates):
        raise ValueError("variants에는 출제안 목록이 필요합니다.")
    packet = [{"key": "original", "prompt": item["prompt"], "visual": item.get("visual", "")}]
    known = {compact(item["prompt"])}
    book = refresh(job.root)
    scope = bind_scope(job.scope(), courses=[draft["course"]])
    from .selection import judge, plan_index, source_scope, teaching_profile

    stored = job.path / "심화주제안.json"
    planning = plan_index(read_json(stored), [item]).get(item["id"]) if stored.is_file() else None
    if planning:
        plan_index({"items": [planning]}, [item], importing=True)
        if planning.get("source_issue"):
            raise ValueError(planning["source_issue"])
    sourced = {**item, "editorial": draft}
    profile = teaching_profile(sourced, planning)
    source_scope(sourced, profile, planning, scope)
    for n, v in enumerate(candidates, 1):
        if v.get("mode") not in MODES:
            raise ValueError("변형 유형을 확인하세요.")
        if "plan_id" in v:
            options = (planning or {}).get("directions", [])
            option = next((p for p in options if p["key"] == v["plan_id"]), None)
            if not option or v["mode"] != "심화변형":
                raise ValueError("원문에 등록된 심화 방향의 plan_id를 확인하세요.")
            judged = judge(option, planning["topic"], planning["solution"], scope, draft["course"], draft["unit"])
            if not judged["priority"]:
                raise ValueError(judged["reason"])
        check_declared(draft, v, scope)
        for key in ("prompt", "answer", "direction", "difference"):
            text_field(v, key)
        # Submit the styled prompt itself to the independent reader and bind its hash.
        v["prompt"], phrasing = book.polish(v["prompt"], course=draft["course"])
        if phrasing:
            v["phrasing"] = phrasing
        check_item(v)
        check_design(v)
        check_authored_math(v)
        check_step_links(v, base_steps)
        normalized = compact(v["prompt"])
        if normalized in known:
            raise ValueError("원문·기존 후보와 발문이 같습니다.")
        known.add(normalized)
        packet.append({"key": f"q{n}", "prompt": v["prompt"]})
    review_scope = {"course": draft["course"], **scope}
    if not any(v["mode"] == "심화변형" for v in candidates):
        review_scope["unit"] = draft["unit"]
    for p, record in zip(packet, [draft, *candidates], strict=True):
        p["scope"] = review_scope
        p["review_basis_sha256"] = digest(encoded({
            "standard": STANDARD, "learning_point": record.get("learning_point"), "design": record.get("design"),
            "verification": record.get("verification"), "figures": record.get("figures", []),
            "difficulty_check": record.get("difficulty_check"),
        }))
        p["question_hash"] = digest(encoded(p))
    bundle = {"item": item["id"], "revision": item["revision"], "draft": draft, "standard": STANDARD,
              "packet_sha256": digest(encoded(packet)), "scope": scope}
    signature = digest(encoded(bundle))[:20]
    directory = job.path / "출제안" / signature
    write_json(directory / "작성본.json", bundle)
    write_json(directory / "문제전용.json", packet)
    return directory


def accept(job, key: str, reader_path: Path):
    if not re.fullmatch(r"[a-f0-9]{20}", key):
        raise ValueError("잘못된 출제안 ID입니다.")
    directory = job.path / "출제안" / key
    bundle = read_json(directory / "작성본.json")
    draft = bundle["draft"]
    packet = read_json(directory / "문제전용.json")
    if digest(encoded(bundle))[:20] != key:
        raise ValueError("작성본이 해당 출제안 판본과 다릅니다.")
    standard = bundle.get("standard")
    reviewed = PROTOCOL_BY_STANDARD.get(standard, 0)
    scope = bind_scope(job.scope(), courses=[draft["course"]]) if reviewed >= 4 else job.scope()
    if reviewed and (bundle["packet_sha256"] != digest(encoded(packet)) or bundle["scope"] != scope):
        raise ValueError("독립 검토의 발문 판본 또는 수업 범위가 달라졌습니다.")
    if standard != STANDARD and not any(i.get("editorial", {}).get("draft_id") == key for i in job.items()):
        raise ValueError("이전 기준의 미채택 원고입니다. 현행 기준으로 author를 다시 실행하세요.")
    reader = read_json(reader_path)
    if text_field(reader, "reader") == draft["author"].strip():
        raise ValueError("작성과 독립 검토 기록의 담당자가 같습니다.")
    rows = reader.get("items", [])
    if not isinstance(rows, list) or len(rows) != len(packet) or any(not isinstance(r, dict) for r in rows):
        raise ValueError("원문과 모든 후보의 검토 결과가 필요합니다.")
    by_key = {text_field(v, "key"): v for v in rows}
    if set(by_key) != {p["key"] for p in packet}:
        raise ValueError("독립 검토의 문항 번호가 문제 전용 판본과 다릅니다.")
    for p, v in zip(packet, [draft, *draft["variants"]], strict=True):
        proof = by_key.get(p["key"], {})
        answer = text_field(proof, "answer")
        matches = (answers_match(answer, v["answer"]) if reviewed
                   else compact(answer) == compact(v["answer"]))
        if proof.get("question_hash") != p["question_hash"] or not matches:
            raise ValueError(f"{p['key']}번 판본 또는 독립 답이 일치하지 않습니다.")
        text_field(proof, "proof")
        if p["key"] != "original" and proof.get("mode") != v["mode"]:
            raise ValueError("작성자와 독립 검토자의 변형 유형 판정이 다릅니다.")
        if p["key"] != "original" and reviewed:
            check_review(v, proof.get("quality_review"), protocol=reviewed)
        if v.get("choice_label") and proof.get("choice_label") != v["choice_label"]:
            raise ValueError("작성한 정답 번호가 문제 전용 검토에서 확인한 보기 번호와 다릅니다.")
    with job.db:
        job.db.execute("BEGIN IMMEDIATE")
        record = next((x for x in job.items() if x["id"] == bundle["item"]), None)
        if not record:
            raise ValueError("원문 문항을 찾을 수 없습니다.")
        if record.get("editorial", {}).get("draft_id") == key:
            if record["editorial"]["reviews"] != by_key or record["editorial"]["reader"] != reader["reader"]:
                raise ValueError("이미 채택한 판본의 독립 검토와 다른 회신입니다.")
            if not (directory / "독립검토.json").is_file():
                write_json(directory / "독립검토.json", reader)
            return record["id"]
        revision = record.pop("revision")
        if revision != bundle["revision"]:
            raise ValueError("작성 후 원문 판본이 변경됐습니다.")
        record["editorial"] = {**draft, "draft_id": key, "standard": bundle.get("standard"),
                               "reviews": by_key, "reader": reader["reader"]}
        revision = digest(encoded(record))
        job.db.execute(
            "INSERT OR IGNORE INTO revisions VALUES(?,?,?)",
            (record["id"], revision, encoded(record).decode()),
        )
        job.db.execute("UPDATE current_items SET revision=? WHERE id=?", (revision, record["id"]))
        write_json(directory / "독립검토.json", reader)
    return record["id"]
