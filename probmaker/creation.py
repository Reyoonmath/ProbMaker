"""Register a CSAT-style original with its brief and actual comparison-exam steps."""

import re

import yaml

from .files import digest, encoded, read_json
from .intake import compact
from .resources import MATHDB, enable_mathdb
from .quality import check_declared, text_field
from .standards import MARKS, split_options
from .workflow import direct_records, save_build


def comparison_exams(item):
    refs = item.get("references")
    if not isinstance(refs, list) or not refs:
        raise ValueError(
            "창작에는 비교할 평가원 기출 ID와 실제 풀이 단계가 필요합니다."
        )
    exams = []
    for ref in refs:
        key = text_field(ref, "id")
        if not re.fullmatch(r"KICE-[A-Za-z0-9-]+", key):
            raise ValueError(f"평가원 기출 ID를 확인하세요: {key}")
        paths = list((MATHDB / "data/exams/items").rglob(key + ".yaml"))
        if len(paths) != 1:
            raise ValueError(f"기출 원장에서 유일하게 찾을 수 없는 ID입니다: {key}")
        raw = paths[0].read_bytes()
        record = yaml.safe_load(raw)
        if record["id"] != key or record["difficulty"].get("status") != "calibrated":
            raise ValueError(f"기출 판본과 확정 난도를 확인하세요: {key}")
        context = record.get("registration", {}).get("curriculum")
        if not context:
            enable_mathdb()
            from mathconceptdb.exam_bank import curriculum_context

            context = curriculum_context(MATHDB, item_ids={key}).get(key, {})
        route_id, step = text_field(ref, "route"), ref.get("step")
        route = next((r for r in record["routes"] if r["id"] == route_id), {})
        steps = route.get("steps", [])
        if type(step) is not int or not 1 <= step <= len(steps):
            raise ValueError(f"기출 {key}의 실제 풀이 경로와 단계 번호를 확인하세요.")
        primary = text_field(context.get("classroom"), "course")
        classrooms = {
            c["course"]: c
            for c in [context["classroom"], *context.get("additional_classrooms", [])]
        }
        course = route.get(
            "classroom_course",
            item["course"] if item["course"] in classrooms else primary,
        )
        if course not in classrooms:
            raise ValueError(
                f"기출 {key}의 풀이 경로와 현행 과목 분류가 일치하지 않습니다."
            )
        keyed = record.get("answer_key_check", {}).get("forms", [])
        multiple_choice = (
            bool(record.get("choice_values"))
            or any(f.get("choice_index") in range(1, 6) for f in keyed)
            or str(record.get("answer", "")).lstrip().startswith(tuple(MARKS))
        )
        exams.append(
            {
                "id": key,
                "record_sha256": digest(raw),
                "course": course,
                "classroom_sha256": digest(encoded(classrooms[course])),
                "kind": record["kind"],
                "response_form": "선택형" if multiple_choice else "단답형",
                "level": record["difficulty"]["level"],
                "exam": record["exam"],
                "statement": record["statement"],
                "route": route_id,
                "step": step,
                "reason": text_field(steps[step - 1], "reason"),
                "comparison": text_field(ref, "comparison"),
            }
        )
    if not any(
        r["course"] == item["course"]
        and r["kind"] == "original"
        and r["level"] in (4, 5)
        for r in exams
    ):
        raise ValueError(
            "주평가 과목의 난도 4·5 수능 또는 평가원 모의평가 원기출을 포함하세요."
        )
    form = "선택형" if split_options(item["prompt"])[1] else "단답형"
    if not any(
        r["course"] == item["course"]
        and r["kind"] == "original"
        and r["response_form"] == form
        for r in exams
    ):
        raise ValueError(
            f"주평가 과목에서 같은 응답 형식({form})을 사용한 수능·평가원 기출을 포함하세요."
        )
    return exams


def create(job, path):
    manuscript = read_json(path)
    rows = (
        manuscript.get("items", [manuscript]) if isinstance(manuscript, dict) else None
    )
    if (
        not isinstance(rows, list)
        or not rows
        or any(not isinstance(r, dict) for r in rows)
    ):
        raise ValueError("창작 원고 한 건 또는 items 목록을 지정하세요.")
    sources, variants, counts = [], [], []
    ids, prompts = set(), set()
    for row in rows:
        item = {**row, "mode": "문항 제작"}
        if "reader_proof" in item:
            raise ValueError("창작 문항의 독립 풀이는 해설지작성 회신으로 접수하세요.")
        for key in ("author", "brief", "course", "unit", "prompt", "answer"):
            text_field(item, key)
        name = text_field(item, "creation_id")
        body = compact(split_options(item["prompt"])[0])
        if not re.fullmatch(r"[\w-]{1,72}", name) or name in ids or body in prompts:
            raise ValueError("창작 ID와 발문은 묶음 안에서 고유해야 합니다.")
        ids.add(name)
        prompts.add(body)
        check_declared(item, item, job.scope())
        item["references"] = comparison_exams(item)
        anchor = item["references"][0]
        src = {
            "id": f"창작/{name}",
            "origin": "creation",
            "ref": name,
            "course": item["course"],
            "unit": item["unit"],
            "original_prompt": anchor["statement"],
            "brief": item["brief"],
        }
        if item.get("source_item"):
            parent = direct_records(job.items(), [item["source_item"]])[0]
            if not parent["prompt"].strip() or parent.get("scan"):
                raise ValueError("지정한 원문을 먼저 판독한 뒤 창작 원고에 연결하세요.")
            src.update(
                parent_id=parent["id"],
                parent_revision=parent["revision"],
                original_prompt=parent["prompt"],
                original_visual=parent.get("visual", ""),
            )
        compared = [
            src["original_prompt"],
            *(r["statement"] for r in item["references"]),
        ]
        if any(
            body == compact(re.sub(r"\[\d+점\]", "", statement))
            for statement in compared
        ):
            raise ValueError(
                "창작 발문이 비교 원문과 같습니다. 새 판단을 요구하는지 확인하세요."
            )
        src["revision"] = digest(encoded({"source": src, "manuscript": item}))
        item.update(
            id=src["id"] + "/문항 제작/1",
            spec={"family": "original"},
            source_ref=name,
            source_revision=src["revision"],
            ordinal=1,
        )
        sources.append(src)
        variants.append(item)
        counts.append(
            {
                "source": src["id"],
                "mode": item["mode"],
                "requested": 1,
                "prepared": 1,
                "remaining": 0,
                "reason": "",
            }
        )
    return save_build(job, sources, variants, counts)
