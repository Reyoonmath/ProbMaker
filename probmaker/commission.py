"""Exchange question-bound orders and reviewed results with the two production projects."""
from __future__ import annotations

import json
import math
import os
from io import BytesIO
from pathlib import Path
from zipfile import ZipFile

from PIL import Image

from .files import digest, encoded, read_json, write_bytes, write_json
from .intake import compact
from .resources import exchange_root
from .quality import (
    DESIGNED,
    PROTOCOL_BY_STANDARD,
    STANDARDS_BY_PROTOCOL,
    check_concepts,
    check_declared,
    check_first_judgment,
    check_read_answer,
    check_review,
    text_field,
)
from .standards import FIGURE_REFERENCE, answers_match, proviso_warning

FIGURE = "그림제작소"
SOLVE = "해설지작성"
SHEET = "변형문제"
ORIGINAL_SHEET = "수능형 창작문항"
FORMAT = "endnotes-v1"


def quality_protocol(manifest):
    version = manifest.get("quality_protocol")
    standard = manifest.get("editorial_standard")
    if standard is not None and not isinstance(standard, str):
        raise ValueError("제작 판본의 품질 검토 형식을 확인하세요.")
    expected = PROTOCOL_BY_STANDARD.get(standard)
    if version is None and expected is None:
        return 0
    # Historical v2/v3 also accepted custom editorial labels with an explicit protocol.
    if (type(version) is not int or version not in STANDARDS_BY_PROTOCOL
            or (expected != version and (expected is not None or version >= 4))):
        raise ValueError("제작 판본의 품질 검토 형식을 확인하세요.")
    return version


def sheet_name(variants):
    if variants and all(item.get("mode") == "문항 제작" for item in variants):
        return ORIGINAL_SHEET
    return SHEET


def owner(project):
    exchange = exchange_root()
    if exchange is not None:
        return exchange / {FIGURE: "figure", SOLVE: "solve"}[project]
    defaults = {FIGURE: ("PROBMAKER_FIGURE", "Figure v1"), SOLVE: ("PROBMAKER_SOLVE", "Solve v1")}
    env, name = defaults[project]
    return Path(os.environ.get(env, Path(__file__).resolve().parents[2] / name)).resolve()


def figure_specs(variant):
    specs = variant.get("figures", [])
    family = variant["spec"]["family"]
    if "figures" not in variant and family in {"composition", "ordered_roots"}:
        axis = variant["spec"]["axis"]
        specs = [{"description": f"위로 열린 포물선 y=f(x), 서로 다른 두 양의 x절편, 대칭축 x={axis}. 원점 O와 좌표축, y=f(x), 대칭축 점선과 {axis}만 표기한다. 두 영점과 꼭짓점의 수치는 표시하지 않는다.", "width_mm": 54}]
    if not isinstance(specs, list) or any(not isinstance(spec, dict) for spec in specs):
        raise ValueError("그림 의뢰는 그림별 목록으로 지정하세요.")
    result = []
    for index, spec in enumerate(specs, 1):
        text_field(spec, "description")
        width = spec.get("width_mm", 54)
        if isinstance(width, bool) or not isinstance(width, (float, int)) or not math.isfinite(width) or not 0 < width <= 166:
            raise ValueError("그림의 인쇄 폭을 본문 폭 이내의 mm 단위로 지정하세요.")
        placement = spec.get("placement", "problem")
        if placement not in {"problem", "endnote"}:
            raise ValueError("그림 위치는 problem 또는 endnote입니다.")
        result.append({"id": f"{variant['id']}/그림{index}", "description": spec["description"],
                       "width_mm": width, "placement": placement})
    prompt = variant["prompt"]
    if not any(s["placement"] == "problem" for s in result) and FIGURE_REFERENCE.search(prompt):
        raise ValueError("발문이 참조하는 그림의 작도 조건을 figures에 등록하세요.")
    return result


def requests(manifest, assets=()):
    current = quality_protocol(manifest)
    sources = {s["id"]: s for s in manifest["sources"]}
    figures, questions, comparison = [], [], []
    for number, v in enumerate(manifest["variants"], 1):
        src = sources[v["id"].rsplit("/", 2)[0]]
        qhash = digest(v["prompt"].encode("utf8"))
        drawings = figure_specs(v)
        figures.extend({**s, "number": number, "question_sha256": qhash, "prompt": v["prompt"]} for s in drawings)
        pictures = [{k: asset[k] for k in ("id", "sha256", "placement", "width_mm", "file")}
                    for asset in assets if asset["number"] == number]
        questions.append({"id": v["id"], "number": number, "source_ref": src["ref"], "mode": v["mode"],
                          "course": src["course"], "unit": src["unit"], "question_sha256": qhash,
                          "original_sha256": digest(src["original_prompt"].encode("utf8")),
                          "prompt": v["prompt"], "figures": pictures})
        comparison.append({"id": v["id"], "number": number, "source_ref": src["ref"],
                           "original_prompt": src["original_prompt"], "original_visual": src.get("original_visual", ""),
                           "course": src["course"], "unit": src["unit"], "mode": v["mode"]})
        if current:
            if v["mode"] in DESIGNED:
                design = v["design"]
                comparison[-1].update(learning_point=v["learning_point"], cue=design["cue"], step=design["step"],
                                      clauses=[c["clause"] for c in design["conditions"]],
                                      difficulty=v["difficulty_check"], originality=design["originality"])
                if current >= 3 and v["mode"] == "심화변형":
                    del questions[-1]["unit"]
                    comparison[-1]["source_unit_focus"] = design["source_unit_focus"]
                if v.get("verification"):
                    comparison[-1]["verification"] = v["verification"]
                if v.get("references"):
                    comparison[-1]["references"] = v["references"]
            if current >= 4:
                if v["spec"]["family"] in {"editorial", "collection"} and v.get("step_links"):
                    comparison[-1]["step_links"] = v["step_links"]
                    comparison[-1]["source_solution"] = src["solution"]
                    comparison[-1]["variant_solution"] = v["solution"]
                comparison[-1]["warnings"] = manifest["comparison_warnings"].get(v["id"], [])
            warning = proviso_warning(v["prompt"])
            if warning:
                comparison[-1]["wording_review"] = warning
    def packet(name, items):
        data = {"schema": 1, "project": name, "items": items}
        if name == SOLVE and current:
            data.update(schema=current, editorial_standard=manifest["editorial_standard"],
                        review_sha256=digest(encoded(manifest["review_guide"])),
                        manuscript_sha256=digest(encoded(manifest["variants"])),
                        comparison_sha256=digest(encoded(comparison)), scope=manifest["scope"])
        return {**data, "request_sha256": digest(encoded(data))}
    return packet(FIGURE, figures), packet(SOLVE, questions), comparison


def inbox(project, packet):
    if exchange_root() is not None:
        return owner(project) / packet["request_sha256"]
    base = ("input",) if project == FIGURE else ("records", "requests")
    return owner(project).joinpath(*base, "문항제작소", packet["request_sha256"])


def fixed_file(path, data):
    if path.is_file():
        if path.read_bytes() != data:
            raise ValueError(f"이미 보관된 같은 지문의 파일 내용이 다릅니다: {path}")
    else:
        write_bytes(path, data)


def storage(job, manifest, project):
    return job.path / "프로젝트회신" / manifest["signature"] / project


def active(job, manifest, project):
    base = storage(job, manifest, project)
    pointer = base / "현재.json"
    if not pointer.is_file():
        return None
    key = read_json(pointer)["sha256"]
    if len(key) != 64 or any(c not in "0123456789abcdef" for c in key):
        raise ValueError("프로젝트 회신 지문이 올바르지 않습니다.")
    file = base / key / "결과.json"
    data = file.read_bytes()
    if digest(data) != key:
        raise ValueError("보관한 프로젝트 회신이 변경되었습니다.")
    return file.parent, json.loads(data.decode("utf-8-sig")), key


def check_reply(result, packet):
    if not isinstance(result, dict) or result.get("project") != packet["project"] or result.get("request_sha256") != packet["request_sha256"]:
        raise ValueError("프로젝트 또는 의뢰 지문이 현재 원고와 다릅니다.")
    rows = result.get("items")
    if not isinstance(rows, list) or any(not isinstance(r, dict) for r in rows):
        raise ValueError("문항별 프로젝트 회신 목록이 필요합니다.")
    indexed = {r.get("id"): r for r in rows}
    if len(indexed) != len(rows) or set(indexed) != {r["id"] for r in packet["items"]}:
        raise ValueError("의뢰와 회신의 문항 또는 그림 ID가 일치하지 않습니다.")
    return indexed


def picture_assets(job, manifest, required=True):
    packet, _, _ = requests(manifest)
    if not packet["items"]:
        return [], None
    receipt = active(job, manifest, FIGURE)
    if receipt is None:
        if required:
            raise ValueError("그림제작소 회신을 기다리는 그림이 있습니다.")
        return [], None
    directory, data, key = receipt
    rows = check_reply(data, packet)
    assets = []
    for index, spec in enumerate(packet["items"], 1):
        row = rows[spec["id"]]
        name = f"도판{index}.png"
        path = directory / name
        if not path.is_file():
            path = directory / (row["sha256"] + ".png")
        if digest(path.read_bytes()) != row["sha256"]:
            raise ValueError("보관한 그림 바이트가 그림제작소 회신과 다릅니다.")
        assets.append({**spec, "sha256": row["sha256"], "file": "그림/" + name, "path": str(path)})
    return assets, key


def needs_first_read(manifest):
    return quality_protocol(manifest) and (
        manifest.get("handoff_format") == "json" or any(v["mode"] in DESIGNED for v in manifest["variants"])
    )


def first_read_rows(packet, first, *, numeric=False):
    if not isinstance(first, dict) or first.get("project") != SOLVE:
        raise ValueError("문제만 보고 작성한 최초풀이.json을 먼저 접수하세요.")
    text_field(first, "reviewer")
    selected = [q for q in packet["items"] if q["mode"] in DESIGNED]
    rows = check_reply(first, {**packet, "items": selected})
    for q in selected:
        row = rows[q["id"]]
        if row.get("question_sha256") != q["question_sha256"]:
            raise ValueError("최초 풀이가 현재 발문 판본과 다릅니다.")
        for key in ("answer", "inferred_learning_point", "decisive_step", "shortest_solution"):
            text_field(row, key)
        if packet["schema"] >= 4:
            check_first_judgment(row)
        if packet["schema"] >= 3 and q["mode"] == "심화변형":
            text_field(row, "main_unit")
        if q["mode"] == "문항 제작" and (type(row.get("difficulty_level")) is not int or not 1 <= row["difficulty_level"] <= 6):
            raise ValueError("목표 난도를 공개하기 전 독자의 독립 등급이 필요합니다.")
    if numeric:
        questions = [q for q in packet["items"] if q["mode"] == "숫자변형"]
        independent = check_reply({**first, "items": first.get("numeric_items", [])}, {**packet, "items": questions})
        for q in questions:
            row = independent[q["id"]]
            if row.get("question_sha256") != q["question_sha256"]:
                raise ValueError("숫자변형 최초 풀이가 현재 발문 판본과 다릅니다.")
            text_field(row, "answer")
            text_field(row, "shortest_solution")
        rows.update(independent)
    return rows


def blind_receipt(job, packet):
    return job.path / "최초풀이" / packet["request_sha256"] / "최초풀이.json"


def stored_first(job, manifest, packet):
    if not needs_first_read(manifest):
        return None
    path = blind_receipt(job, packet)
    if not path.is_file():
        raise ValueError("최초풀이.json을 제출하고 dispatch로 접수한 뒤 비교 검토하세요.")
    first = read_json(path)
    ledger = job.db.execute("SELECT sha256 FROM first_reads WHERE request=?", (packet["request_sha256"],)).fetchone()
    if not ledger or ledger[0] != digest(encoded(first)):
        raise ValueError("보관한 최초 풀이가 접수 원장과 다릅니다.")
    return first


def verify_solutions(manifest, packet, result, first=None):
    rows = check_reply(result, packet)
    writer, reader = (text_field(result, key) for key in ("writer", "reviewer"))
    if writer == reader:
        raise ValueError("해설지작성의 작성 담당과 별도 독자 검토 담당을 기록하세요.")
    blind = first_read_rows(packet, first, numeric=manifest.get("handoff_format") == "json") if needs_first_read(manifest) else {}
    if blind and (reader != first["reviewer"].strip() or result.get("first_read_sha256") != digest(encoded(first))):
        raise ValueError("최종 회신의 독자 또는 최초 풀이 지문이 접수 기록과 다릅니다.")
    current = quality_protocol(manifest)
    sources = {s["id"]: s for s in manifest["sources"]} if current >= 3 else {}
    for item, variant in zip(packet["items"], manifest["variants"], strict=True):
        source = sources[variant["id"].rsplit("/", 2)[0]] if current >= 3 else item
        row = rows[item["id"]]
        matches = (answers_match(row.get("answer"), variant["answer"]) if current
                   else compact(str(row.get("answer", ""))) == compact(variant["answer"]))
        if row.get("question_sha256") != item["question_sha256"] or not matches:
            raise ValueError(f"{item['number']}번 해설의 발문 지문 또는 독립 정답이 다릅니다.")
        if row.get("choice_label") != variant.get("choice_label"):
            raise ValueError(f"{item['number']}번 해설의 정답 선택지가 다릅니다.")
        solution = row.get("solution")
        if not isinstance(solution, list) or not solution or any(not isinstance(line, str) or not line.strip() or line.count("$") % 2 for line in solution):
            raise ValueError("미주에 넣을 해설 본문과 닫힌 수식 구분자가 필요합니다.")
        audit = row.get("assessment", {})
        if (not isinstance(audit, dict) or audit.get("in_scope") is not True
                or any(audit.get(k) != source[k] for k in ("course", "unit"))
                or not isinstance(audit.get("concepts"), list) or not audit["concepts"]
                or not all(isinstance(t, str) and t.strip() for t in audit["concepts"])):
            raise ValueError(f"{item['number']}번의 발문과 해설이 원문 교육과정 안인지 확인되지 않았습니다.")
        text_field(audit, "scope_reason")
        if current:
            check_declared(source, variant, manifest["scope"], protocol=current)
            judgments = ()
            if current >= 4 and item["id"] in blind and item["mode"] in DESIGNED:
                initial = blind[item["id"]]
                judgments = (("최초풀이 결정 단계", initial["decisive_step"]),
                             ("최초풀이 최단 풀이", initial["shortest_solution"]))
            warnings = check_concepts(audit, manifest["scope"], protocol=current,
                                      solution=solution, prompt=item.get("prompt", ""), judgments=judgments)
            if current >= 4:
                rows[item["id"]] = {**row, "curriculum_warnings": warnings}
            author = variant.get("manuscript_author", variant.get("author"))
            if author and author.strip() in (writer, reader):
                raise ValueError("출제 원고와 별도로 문제만 받은 해설 작성자·독자가 필요합니다.")
        if current and item["mode"] in DESIGNED:
            review = audit.get("quality_review")
            initial = blind[item["id"]]
            check_review(variant, review, protocol=current, first=initial)
            if current >= 3 and item["mode"] == "심화변형" and initial["main_unit"] != review["main_unit"]:
                raise ValueError("최초 풀이에서 판정한 주평가 단원과 최종 회신의 기록이 다릅니다.")
            if (not answers_match(initial["answer"], variant["answer"])
                    or initial.get("choice_label") != variant.get("choice_label")
                    or any(initial[k] != review[k] for k in ("inferred_learning_point", "decisive_step", "shortest_solution"))):
                raise ValueError("최초 독립 답·선지·판단을 대조하세요. 출제 의도 공개 후 최초 풀이를 바꿀 수 없습니다.")
            if item["mode"] == "문항 제작":
                level = audit.get("difficulty_level")
                if type(level) is not int or level != variant["difficulty_check"]["level"] or level != initial["difficulty_level"]:
                    raise ValueError("독립 판정한 창작 난도가 목표 등급과 다릅니다.")
                text_field(audit, "difficulty_reason")
        elif manifest.get("editorial_standard"):
            text_field(audit, "learning_point")
        if item["mode"] == "심화변형":
            if manifest.get("editorial_standard") and audit.get("listing_only") is not False:
                raise ValueError(f"{item['number']}번 심화변형의 단순 나열 여부를 확인하세요.")
            if audit.get("difficulty_relation") not in {"동등", "상승"}:
                raise ValueError(f"{item['number']}번 심화변형의 난도 하한을 충족하지 못했습니다.")
            text_field(audit, "difficulty_reason")
    return rows


def receive(job, manifest, project, file):
    if manifest.get("format") != FORMAT:
        raise ValueError("현재 미주 형식으로 make를 실행하세요.")
    path = Path(file).resolve(strict=True)
    if not path.is_relative_to(owner(project)):
        raise ValueError(f"{project} 프로젝트에서 반환한 결과 파일을 지정하세요.")
    figures, solve, _ = requests(manifest, picture_assets(job, manifest)[0] if project == SOLVE else [])
    packet = figures if project == FIGURE else solve
    if exchange_root() is not None and not path.is_relative_to(inbox(project, packet).resolve()):
        raise ValueError("현재 의뢰 폴더에 반환한 결과 파일을 지정하세요.")
    if not packet["items"]:
        raise ValueError("현재 판본에 해당 프로젝트 의뢰가 없습니다.")
    contents = path.read_bytes()
    result = json.loads(contents.decode("utf-8-sig"))
    rows = check_reply(result, packet)
    blobs = {}
    if project == FIGURE:
        for index, spec in enumerate(packet["items"], 1):
            row = rows[spec["id"]]
            asset = (path.parent / str(row.get("file", ""))).resolve(strict=True)
            permitted = inbox(project, packet).resolve() if exchange_root() is not None else owner(FIGURE)
            if not asset.is_relative_to(permitted):
                raise ValueError("그림제작소의 PNG와 그림 검수 소견이 필요합니다.")
            text_field(row, "review")
            binary = asset.read_bytes()
            if row.get("sha256") != digest(binary):
                raise ValueError("그림 파일 지문이 회신과 다릅니다.")
            with Image.open(BytesIO(binary)) as im:
                if im.format != "PNG":
                    raise ValueError("그림제작소의 삽입용 PNG를 지정하세요.")
                im.verify()
            blobs[f"도판{index}.png"] = binary
    else:
        checked = verify_solutions(manifest, packet, result, stored_first(job, manifest, packet))
        if packet["schema"] >= 4:
            warnings = [{"id": key, "warnings": row["curriculum_warnings"]} for key, row in checked.items()
                        if row.get("curriculum_warnings")]
            if warnings:
                blobs["해설진도_확인.json"] = encoded(warnings)
    key = digest(contents)
    directory = storage(job, manifest, project)
    with job.db:
        job.db.execute("BEGIN IMMEDIATE")
        fixed_file(directory / key / "결과.json", contents)
        for name, data in blobs.items():
            fixed_file(directory / key / name, data)
        record = {"sha256": key, "origin": str(path), "request_sha256": packet["request_sha256"]}
        if not (directory / key / "출처.json").exists():
            write_json(directory / key / "출처.json", record)
        write_json(directory / "현재.json", record)
    return key


def share_comparison(job, manifest, packet, directory, comparison):
    if needs_first_read(manifest):
        submitted = directory / "최초풀이.json"
        saved = blind_receipt(job, packet)
        if submitted.is_file():
            first = read_json(submitted)
            rows = first_read_rows(packet, first, numeric=manifest.get("handoff_format") == "json")
            for item in manifest["variants"]:
                if item["id"] not in rows:
                    continue
                row = rows[item["id"]]
                check_read_answer(row, item["answer"], digest(item["prompt"].encode("utf8")))
                if row.get("choice_label") != item.get("choice_label"):
                    raise ValueError("최초 풀이의 답·선지가 작성본과 다릅니다. 의도 공개 전에 원고와 독립 풀이를 재검토하세요.")
                author = item.get("manuscript_author", item.get("author", ""))
                if author.strip() == first["reviewer"].strip():
                    raise ValueError("출제자와 다른 독자가 최초 풀이를 작성해야 합니다.")
            data = encoded(first)
            with job.db:
                job.db.execute("BEGIN IMMEDIATE")
                job.db.execute("CREATE TABLE IF NOT EXISTS first_reads(request TEXT PRIMARY KEY, sha256 TEXT NOT NULL)")
                key = packet["request_sha256"]
                fingerprint = digest(data)
                job.db.execute("INSERT OR IGNORE INTO first_reads VALUES(?,?)", (key, fingerprint))
                stored = job.db.execute("SELECT sha256 FROM first_reads WHERE request=?", (key,)).fetchone()[0]
                if stored != fingerprint:
                    raise ValueError("이미 보관된 최초 풀이를 다른 풀이로 교체할 수 없습니다.")
                fixed_file(saved, data)
        if not saved.is_file():
            return
        sealed = stored_first(job, manifest, packet)
        fixed_file(directory / "최초풀이_접수.json", encoded({"first_read_sha256": digest(encoded(sealed))}))
    fixed_file(directory / "원문비교.json", encoded(comparison))


def dispatch(job, manifest):
    if manifest.get("format") != FORMAT:
        raise ValueError("현재 미주 형식으로 make를 실행하세요.")
    assets, key = picture_assets(job, manifest, required=False)
    fig, solve, comparison = requests(manifest, assets)
    if fig["items"] and key is None:
        packet = fig
    else:
        packet = solve
    project = packet["project"]
    if exchange_root() is None and not owner(project).is_dir():
        raise ValueError(f"{project} 프로젝트 위치를 확인하세요: {owner(project)}")
    directory = inbox(project, packet)
    fixed_file(directory / "의뢰.json", encoded(packet))
    if project == SOLVE:
        share_comparison(job, manifest, packet, directory, comparison)
        if quality_protocol(manifest):
            fixed_file(directory / "독자검토기준.json", encoded(manifest["review_guide"]))
        elif manifest.get("editorial_standard"):
            fixed_file(directory / "독자검토기준.json", encoded({
                "기준": manifest["editorial_standard"],
                "learning_point": "문제를 먼저 푼 뒤 연습할 교과 개념·판단·아이디어와 실제 사용 단계를 적는다.",
                "listing_only": "심화변형에서 단순 나열만 늘었으면 true, 분류·경계·구조를 쓰는 학습 목표가 확인되면 false.",
            }))
        for asset in assets:
            fixed_file(directory / asset["file"], Path(asset["path"]).read_bytes())
    if project == SOLVE and manifest.get("handoff_format") != "json":
        from .paper import document
        local = job.path / "의뢰원면" / packet["request_sha256"] / "문제.hwpx"
        with job.db:
            job.db.execute("BEGIN IMMEDIATE")
            if not local.exists():
                local.parent.mkdir(parents=True, exist_ok=True)
                document(local, manifest["variants"], manifest["sources"], assets)
            remote = directory / "문제.hwpx"
            if remote.is_file():
                with ZipFile(local) as previous, ZipFile(remote) as sent:
                    if set(previous.namelist()) != set(sent.namelist()) or any(
                        previous.read(p) != sent.read(p) for p in previous.namelist()
                    ):
                        raise ValueError("프로젝트에 보관된 의뢰 원면이 원고와 다릅니다.")
            else:
                fixed_file(remote, local.read_bytes())
    returned = directory / "결과.json"
    saved = active(job, manifest, project)
    if returned.is_file() and (saved is None or saved[1].get("request_sha256") != packet["request_sha256"]):
        receive(job, manifest, project, returned)
        if project == FIGURE:
            return dispatch(job, manifest)
    return project, directory


def approved(job, manifest):
    if manifest.get("format") != FORMAT:
        raise ValueError("단일 미주 HWPX를 제작할 원고를 make로 준비하세요.")
    assets, figure_key = picture_assets(job, manifest)
    _, packet, _ = requests(manifest, assets)
    receipt = active(job, manifest, SOLVE)
    if not receipt:
        raise ValueError("해설지작성 결과를 receive로 접수한 뒤 조판하세요.")
    _, result, solve_key = receipt
    solutions = verify_solutions(manifest, packet, result, stored_first(job, manifest, packet))
    keys = {SOLVE: solve_key}
    if figure_key:
        keys[FIGURE] = figure_key
    return assets, solutions, keys
