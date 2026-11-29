"""Local writer and independent reader desks for protocol-v4 solution orders."""

from __future__ import annotations

import argparse
import json
import os
import tempfile
import unicodedata
from pathlib import Path

from .commission import SOLVE, check_reply, first_read_rows
from .files import digest, encoded, read_json, write_bytes
from .quality import DESIGNED, PROTOCOL, check_review, text_field, texts
from .standards import MARKS, answers_match, numeric_answer, option_key, split_options


PACKET_KEYS = {
    "schema", "project", "items", "editorial_standard", "review_sha256",
    "manuscript_sha256", "comparison_sha256", "scope", "request_sha256",
}
QUESTION_KEYS = {
    "id", "number", "source_ref", "mode", "course", "unit", "question_sha256",
    "original_sha256", "prompt", "figures",
}
FIGURE_KEYS = {"id", "sha256", "placement", "width_mm", "file"}
FIRST_COPY = ("inferred_learning_point", "decisive_step", "decisive_cue",
              "shortest_solution", "computation_excessive")
FIRST_STAMP = "데스크_최초접수.json"


def fingerprint(value):
    return digest(encoded(value))


def load_order(path, raw=None):
    packet = read_json(path) if raw is None else json.loads(raw.decode("utf-8-sig"))
    if (not isinstance(packet, dict) or set(packet) != PACKET_KEYS
            or packet.get("project") != SOLVE or packet.get("schema") != PROTOCOL):
        raise ValueError("해설지작성의 문제 전용 v4 의뢰.json을 지정하세요.")
    if fingerprint({k: v for k, v in packet.items() if k != "request_sha256"}) != packet["request_sha256"]:
        raise ValueError("의뢰 지문이 현재 파일 내용과 다릅니다.")
    rows = packet["items"]
    if not isinstance(rows, list) or not rows:
        raise ValueError("해설을 의뢰할 문항 목록이 필요합니다.")
    seen = set()
    for row in rows:
        if (not isinstance(row, dict) or set(row) - QUESTION_KEYS
                or row.get("mode") not in DESIGNED | {"숫자변형"}):
            raise ValueError("문제 전용 의뢰의 문항 필드를 확인하세요.")
        qid = text_field(row, "id")
        text_field(row, "prompt")
        if qid in seen or digest(row["prompt"].encode("utf8")) != row.get("question_sha256"):
            raise ValueError(f"중복 문항 또는 발문 지문 불일치: {qid}")
        seen.add(qid)
        figures = row.get("figures")
        if not isinstance(figures, list) or any(
            not isinstance(fig, dict) or set(fig) != FIGURE_KEYS
            or fig.get("placement") not in {"problem", "endnote"} for fig in figures
        ):
            raise ValueError(f"문항의 도판 기록을 확인하세요: {qid}")
    return packet


def figure_files(packet, directory):
    """Read only referenced problem PNGs inside this packet, including after a role transfer."""
    root = directory.resolve(strict=True)
    result = {}
    for question in packet["items"]:
        for figure in question["figures"]:
            if figure["placement"] != "problem":
                continue
            name = text_field(figure, "file")
            parts = name.split("/")
            if (len(parts) != 2 or parts[0] != "그림" or not parts[1].lower().endswith(".png")
                    or any(char in name for char in '\\:<>"|?*') or parts[1].rstrip(" .") != parts[1]):
                raise ValueError(f"본문 도판은 그림/ 아래의 PNG 파일이어야 합니다: {name}")
            relative = Path(*parts)
            target = (root / relative).resolve(strict=True)
            if not target.is_relative_to(root):
                raise ValueError(f"의뢰 폴더 밖의 도판입니다: {name}")
            data = target.read_bytes()
            if digest(data) != figure["sha256"] or (relative in result and result[relative] != data):
                raise ValueError(f"본문 도판의 지문이 다릅니다: {name}")
            result[relative] = data
    return result


def publish(path, data, *, repeat=False):
    """Publish a complete file once, never replacing a form or a previously sealed record."""
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=path.parent) as stage:
        temporary = Path(stage) / "ready"
        temporary.write_bytes(data)
        try:
            if os.name == "nt":
                temporary.rename(path)
            else:
                os.link(temporary, path)
        except FileExistsError:
            if not repeat or fingerprint(read_json(path)) != digest(data):
                raise ValueError(f"기존 파일을 보존했습니다. 경로와 접수 내용을 확인하세요: {path}") from None


def publish_directory(destination, files):
    if destination.exists():
        raise ValueError(f"새 폴더 경로를 지정하세요: {destination}")
    destination.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=destination.parent) as stage:
        folder = Path(stage) / "ready"
        for relative, data in files.items():
            write_bytes(folder / relative, data)
        folder.rename(destination)


def prepare(order, directory):
    raw = order.read_bytes()
    packet = load_order(order, raw)
    files = {Path("의뢰.json"): raw, **figure_files(packet, order.parent)}
    publish_directory(directory, {Path(role) / name: data for role in ("writer", "reader")
                                  for name, data in files.items()})
    return directory


def heading(packet):
    return {"project": SOLVE, "request_sha256": packet["request_sha256"]}


def identity(name):
    if not isinstance(name, str) or not name.strip():
        raise ValueError("실제 담당자를 구별할 이름이 필요합니다.")
    return "".join(unicodedata.normalize("NFKC", name).casefold().split())


def empty_row(question):
    row = {"id": question["id"], "question_sha256": question["question_sha256"], "answer": ""}
    if split_options(question["prompt"])[1]:
        row["choice_label"] = None
    return row


def writer_form(order, output, writer, blank=False):
    identity(writer)
    packet = load_order(order)
    figure_files(packet, order.parent)
    if not blank:
        from .intake import recognize
        from .maths import solution
        from .verify import blind_solve

    rows = []
    for q in packet["items"]:
        row = {**empty_row(q), "solution": [], "writer_note": ""}
        if not blank:
            spec = recognize(q["prompt"])
            if spec is not None:
                answer, steps = solution(spec)
                if not answers_match(answer, blind_solve(spec)["answer"]):
                    raise ValueError(f"{q['number']}번의 두 계산 결과가 다릅니다.")
                row.update(answer=answer, solution=steps)
                options = split_options(q["prompt"])[1]
                matches = [mark for mark, value in zip(MARKS, options) if answers_match(answer, value)]
                if len(matches) == 1:
                    row["choice_label"] = matches[0]
        rows.append(row)
    publish(output, encoded({**heading(packet), "writer": writer.strip(), "items": rows}))
    return output


def reader_form(order, output, reviewer):
    identity(reviewer)
    packet = load_order(order)
    figure_files(packet, order.parent)
    rows = []
    for q in packet["items"]:
        row = {**empty_row(q), "shortest_solution": ""}
        if q["mode"] in DESIGNED:
            row.update(inferred_learning_point="", decisive_step="", decisive_cue="", computation_excessive=None)
        if q["mode"] == "심화변형":
            row["main_unit"] = ""
        if q["mode"] == "문항 제작":
            row["difficulty_level"] = None
        rows.append(row)
    publish(output, encoded({**heading(packet), "reviewer": reviewer.strip(), "items": rows}))
    return output


def check_answer(question, row):
    if row.get("question_sha256") != question["question_sha256"]:
        raise ValueError(f"{question['number']}번 발문 지문이 다릅니다.")
    answer = text_field(row, "answer")
    _, options = split_options(question["prompt"])
    mark = row.get("choice_label")
    if options:
        if mark not in tuple(MARKS):
            raise ValueError(f"{question['number']}번의 선택지 기호를 적으세요.")
        value = options[MARKS.index(mark)]
        if option_key(answer) is not None and option_key(value) is not None and not answers_match(answer, value):
            raise ValueError(f"{question['number']}번의 수치 답과 선택한 선지가 다릅니다.")
    elif mark is not None or not numeric_answer(answer):
        raise ValueError(f"{question['number']}번 단답형의 답은 1~999의 자연수 하나입니다.")


def seal_first(order, submission):
    packet, form = load_order(order), read_json(submission)
    rows = check_reply(form, packet)
    reviewer = text_field(form, "reviewer")
    first = {**heading(packet), "reviewer": reviewer, "items": [], "numeric_items": []}
    for q in packet["items"]:
        row = rows[q["id"]]
        check_answer(q, row)
        text_field(row, "shortest_solution")
        first["items" if q["mode"] in DESIGNED else "numeric_items"].append(row)
    first_read_rows(packet, first, numeric=True)
    directory = order.parent
    result = directory / "최초풀이.json"
    publish(result, encoded(first), repeat=True)
    publish(directory / FIRST_STAMP, encoded({"first_read_sha256": fingerprint(first)}), repeat=True)
    return result


def accepted_first(order, packet):
    directory = order.parent
    first = read_json(directory / "최초풀이.json")
    stamp = {"first_read_sha256": fingerprint(first)}
    if read_json(directory / FIRST_STAMP) != stamp:
        raise ValueError("최초풀이 내용이 독립 제출 시점의 기록과 다릅니다.")
    rows = first_read_rows(packet, first, numeric=True)
    receipt = directory / "최초풀이_접수.json"
    if not receipt.is_file() or read_json(receipt) != stamp:
        raise ValueError("dispatch로 최초 풀이를 접수한 뒤 비교 자료를 여세요.")
    for q in packet["items"]:
        check_answer(q, rows[q["id"]])
        text_field(rows[q["id"]], "shortest_solution")
    return first, rows


def load_comparison(order, packet):
    comparison = read_json(order.parent / "원문비교.json")
    if fingerprint(comparison) != packet["comparison_sha256"]:
        raise ValueError("원문비교 파일이 현재 의뢰의 지문과 다릅니다.")
    return check_reply({**heading(packet), "items": comparison}, packet)


def comparison_inputs(order, draft_file):
    packet = load_order(order)
    first, initial = accepted_first(order, packet)
    draft = read_json(draft_file)
    writer = text_field(draft, "writer")
    if identity(writer) == identity(first["reviewer"]):
        raise ValueError("해설 집필자와 최초 풀이를 제출한 독자는 서로 다른 담당자여야 합니다.")
    written = check_reply(draft, packet)
    for q in packet["items"]:
        row = written[q["id"]]
        check_answer(q, row)
        text_field(row, "writer_note")
        if any(line.count("$") % 2 for line in texts(row, "solution")):
            raise ValueError(f"{q['number']}번 해설의 수식 구분자를 닫으세요.")
    header = {**heading(packet), "writer": writer, "reviewer": first["reviewer"],
              "first_read_sha256": fingerprint(first), "draft_sha256": fingerprint(draft)}
    return packet, header, initial, written, load_comparison(order, packet)


def assessment_form(question, source, first):
    assessment = {"course": source["course"], "unit": source["unit"], "in_scope": None,
                  "concepts": [], "scope_reason": "", "achievement_standards": []}
    mode = question["mode"]
    if mode not in DESIGNED:
        return {**assessment, "learning_point": ""}
    review = {key: first[key] for key in FIRST_COPY}
    review.update(intent_comparison="", intent_aligned=None, conditions=[
        {"clause": clause, "without": ""} for clause in source["clauses"]
    ], load_balance="", existence="", unique_answer="", boundary="", originality="",
                  shortcut_bypasses_goal=None, answer_determined=None, issues=None)
    if len(review["conditions"]) > 1:
        review["condition_flow"] = ""
    if first.get("choice_label") is not None:
        review["option_check"] = ""
    if (source.get("verification") or {}).get("kind") in {"finite", "polynomial"}:
        review["model_alignment"] = ""
    if mode == "심화변형":
        review.update(main_unit=first["main_unit"], unit_comparison="",
                      source_unit_is_central=None, new_judgment_present=None)
        assessment.update(listing_only=None, difficulty_relation="", difficulty_reason="")
    if mode == "문항 제작":
        assessment.update(difficulty_level=first["difficulty_level"], difficulty_reason="")
    return {**assessment, "quality_review": review}


def compare(order, draft_file, directory):
    packet, header, initial, written, originals = comparison_inputs(order, draft_file)
    guide = read_json(order.parent / "독자검토기준.json")
    if fingerprint(guide) != packet["review_sha256"]:
        raise ValueError("독자검토기준이 현재 의뢰의 지문과 다릅니다.")
    evidence, forms = [], []
    for q in packet["items"]:
        qid = q["id"]
        reader, writer, source = initial[qid], written[qid], originals[qid]
        evidence.append({"number": q["number"], "id": qid, "prompt": q["prompt"],
                         "reader": reader, "writer": writer, "comparison": source})
        forms.append({"id": qid, "question_sha256": q["question_sha256"],
                      "accept_solution": None, "solution_comparison": "",
                      "assessment": assessment_form(q, source, reader)})
    publish_directory(directory, {
        Path("대조자료.json"): encoded({**header, "scope": packet["scope"], "items": evidence}),
        Path("독자검토기준.json"): encoded(guide),
        Path("검토.json"): encoded({**header, "items": forms}),
    })
    return directory


def reviewed_assessment(question, decision, source, first):
    audit = decision.get("assessment")
    if (not isinstance(audit, dict) or audit.get("in_scope") is not True
            or any(audit.get(k) != source[k] for k in ("course", "unit"))):
        raise ValueError(f"{question['number']}번의 과목·단원과 진도를 대조하세요.")
    texts(audit, "concepts")
    text_field(audit, "scope_reason")
    mode = question["mode"]
    if mode not in DESIGNED:
        text_field(audit, "learning_point")
        return audit
    review = audit.get("quality_review")
    if not isinstance(review, dict) or any(review.get(k) != first[k] for k in FIRST_COPY):
        raise ValueError("최초 풀이의 판단은 독립 제출 당시 기록과 같아야 합니다.")
    item = {"mode": mode, "design": {"conditions": [{"clause": c} for c in source["clauses"]]},
            "choice_label": first.get("choice_label"), "verification": source.get("verification")}
    check_review(item, review, first=first)
    if mode == "심화변형":
        if (review["main_unit"] != first["main_unit"] or audit.get("listing_only") is not False
                or audit.get("difficulty_relation") not in {"동등", "상승"}):
            raise ValueError("독립 주평가 단원, 심화 판단 및 원문 대비 난도를 확인하세요.")
        text_field(audit, "difficulty_reason")
    if mode == "문항 제작":
        level = audit.get("difficulty_level")
        if type(level) is not int or level != first["difficulty_level"] or level != source["difficulty"]["level"]:
            raise ValueError("최초 난도와 비교 원고의 목표 난도를 확인하세요.")
        text_field(audit, "difficulty_reason")
    return audit


def finish(order, draft_file, review_file, output=None):
    packet, header, initial, written, originals = comparison_inputs(order, draft_file)
    review = read_json(review_file)
    rows = check_reply(review, packet)
    if any(review.get(k) != v for k, v in header.items()):
        raise ValueError("검토한 집필본·최초 풀이·담당자와 현재 제출본이 다릅니다.")
    result = []
    for q in packet["items"]:
        qid = q["id"]
        first, draft, decision = initial[qid], written[qid], rows[qid]
        if (not answers_match(first["answer"], draft["answer"])
                or first.get("choice_label") != draft.get("choice_label")):
            raise ValueError(f"{q['number']}번의 독립 풀이와 집필본의 답·선지가 다릅니다.")
        if decision.get("question_sha256") != q["question_sha256"] or decision.get("accept_solution") is not True:
            raise ValueError(f"{q['number']}번 집필 해설에 대한 독자의 대조와 채택 판단이 필요합니다.")
        note = text_field(decision, "solution_comparison")
        row = {k: draft[k] for k in ("id", "question_sha256", "answer", "solution")}
        if draft.get("choice_label") is not None:
            row["choice_label"] = draft["choice_label"]
        result.append({**row, "assessment": reviewed_assessment(q, decision, originals[qid], first),
                       "writer_note": draft["writer_note"], "solution_comparison": note})
    path = (output or order.parent / "결과.json").resolve()
    if path.name != "결과.json" or not path.is_relative_to(order.parent.resolve()):
        raise ValueError("회신 파일은 현재 의뢰 폴더 또는 그 하위 폴더의 결과.json이어야 합니다.")
    publish(path, encoded({**header, "items": result}), repeat=True)
    return path


def main(argv=None):
    parser = argparse.ArgumentParser(description="문제 전용 해설 집필 및 독립 검토 데스크")
    commands = parser.add_subparsers(required=True)
    for name, function, paths, help_text in [
        ("prepare", prepare, ("order", "directory"), "집필자와 독자의 문제 전용 폴더를 만든다."),
        ("draft", writer_form, ("order", "output"), "집필자가 확인하고 수정할 해설 초안을 만든다."),
        ("first-form", reader_form, ("order", "output"), "독자가 직접 풀어 작성할 최초 풀이 양식을 만든다."),
        ("submit-first", seal_first, ("order", "submission"), "전 문항의 독립 답과 풀이를 봉인한다."),
        ("compare", compare, ("order", "draft_file", "directory"), "접수한 독립 풀이와 집필본을 대조할 자료를 만든다."),
        ("finish", finish, ("order", "draft_file", "review_file"), "독자의 검토를 확인하고 결과.json을 반환한다."),
    ]:
        command = commands.add_parser(name, help=help_text, description=help_text)
        command.set_defaults(function=function)
        for argument in paths:
            command.add_argument(argument, type=Path)
        if name == "draft":
            command.add_argument("--writer", required=True, help="실제 집필자의 이름 또는 고유 식별자")
            command.add_argument("--blank", action="store_true", help="직접 집필할 빈 양식을 사용한다.")
        if name == "first-form":
            command.add_argument("--reviewer", required=True, help="별도 독자의 이름 또는 고유 식별자")
        if name == "finish":
            command.add_argument("--output", type=Path, help="수정 회신을 보관할 의뢰 폴더 아래의 결과.json")
    arguments = vars(parser.parse_args(argv))
    function = arguments.pop("function")
    try:
        print(function(**arguments))
    except (ValueError, OSError, KeyError, TypeError) as exc:
        parser.exit(2, f"해설 데스크 오류: {exc}\n")


if __name__ == "__main__":
    main()
