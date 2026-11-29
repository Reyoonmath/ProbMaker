"""Job ledger, recommendation and content-addressed variant builds."""

from __future__ import annotations

import json
import re
import sqlite3
import subprocess
import sys
from pathlib import Path
from tempfile import TemporaryDirectory

from .curriculum import bind_scope
from .files import digest, encoded, read_json, write_json
from .intake import compact, intake_file, recognize
from .maths import (
    generated_evidence,
    plan_variant,
    publication_text,
    solution,
    source_analysis,
)
from .phrasebook import refresh
from .resources import MATHDB, exchange_root
from .quality import (
    DESIGNED,
    PROTOCOL,
    STANDARD,
    check_declared,
    check_design,
    check_review,
    review_instructions,
    text_field,
)
from .selection import (
    candidates,
    plan_index,
    reading_hash,
    source_scope,
    teaching_profile,
)
from .standards import answers_match, automatic_options, check_set, complexity_warnings


class Job:
    def __init__(self, root: Path, name: str):
        if not re.fullmatch(r"[\w가-힣-]{1,72}", name):
            raise ValueError("작업 ID에는 글자, 숫자, 밑줄, 하이픈을 사용하세요.")
        self.root = root.resolve()
        self.name = name
        self.path = self.root / "jobs" / name
        self.path.mkdir(parents=True, exist_ok=True)
        self.db = sqlite3.connect(self.path / "문항.sqlite3", timeout=30)
        self.db.execute("PRAGMA foreign_keys=ON")
        self.db.executescript("""
            CREATE TABLE IF NOT EXISTS sources(hash TEXT PRIMARY KEY, file TEXT, original_name TEXT);
            CREATE TABLE IF NOT EXISTS revisions(id TEXT, revision TEXT, data TEXT NOT NULL, PRIMARY KEY(id,revision));
            CREATE TABLE IF NOT EXISTS current_items(id TEXT PRIMARY KEY, revision TEXT NOT NULL, seq INTEGER NOT NULL,
                FOREIGN KEY (id,revision) REFERENCES revisions(id,revision));
            CREATE TABLE IF NOT EXISTS builds(signature TEXT PRIMARY KEY, manifest TEXT NOT NULL);
        """)

    def add_source(self, path: Path, reading: Path | None = None):
        key, items = intake_file(path, reading)
        artifact = self.path / "원본" / (key + path.suffix.lower())
        artifact.parent.mkdir(exist_ok=True)
        if not artifact.exists():
            data = path.read_bytes()
            if digest(data) != key:
                raise ValueError("접수 중 원본 파일이 바뀌었습니다.")
            artifact.write_bytes(data)
        if digest(artifact.read_bytes()) != key:
            raise ValueError("보관한 원본의 해시가 다릅니다.")
        with self.db:
            self.db.execute(
                "INSERT OR IGNORE INTO sources VALUES(?,?,?)",
                (key, str(artifact.relative_to(self.path)), path.name),
            )
            active_ids = set()
            for item in items:
                item_id = key[:12] + "/" + str(item["ref"])
                active_ids.add(item_id)
                old = self.db.execute(
                    "SELECT r.data FROM revisions r JOIN current_items c USING(id,revision) WHERE id=?",
                    (item_id,),
                ).fetchone()
                record = {**item, "id": item_id, "source_sha256": key}
                if old:
                    previous = json.loads(old[0])
                    authored = previous.pop("editorial", None)
                    if previous == record or (
                        not reading and not item["spec"] and (previous.get("spec") or authored)
                    ):
                        continue
                revision = digest(encoded(record))
                self.db.execute(
                    "INSERT OR IGNORE INTO revisions VALUES (?,?,?)",
                    (item_id, revision, encoded(record).decode()),
                )
                self.db.execute(
                    """INSERT INTO current_items VALUES(?,?,(SELECT COALESCE(MAX(seq),0)+1 FROM current_items))
                                   ON CONFLICT(id) DO UPDATE SET revision=excluded.revision""",
                    (item_id, revision),
                )
            if reading:
                for (old_id,) in self.db.execute(
                    "SELECT id FROM current_items WHERE id LIKE ?", (key[:12] + "/%",)
                ).fetchall():
                    if old_id not in active_ids:
                        self.db.execute("DELETE FROM current_items WHERE id=?", (old_id,))
        return key, len(items)

    def items(self):
        rows = self.db.execute("""SELECT r.data,c.revision FROM current_items c JOIN revisions r USING(id,revision)
                                ORDER BY c.seq,c.id""").fetchall()
        return [{**json.loads(data), "revision": rev} for data, rev in rows]

    def scope(self):
        path = self.path / "수업범위.json"
        return read_json(path) if path.is_file() else {"courses": [], "units": []}

    def latest_build(self, signature=None):
        if signature is None:
            value = read_json(self.path / "최근제작.json")
            signature = value["signature"]
        if not re.fullmatch(r"[0-9a-f]{20}", signature):
            raise ValueError("잘못된 제작 판본입니다.")
        folder = self.path / "제작" / signature
        manifest = read_json(folder / "제작명세.json")
        if manifest["signature"] != signature:
            raise ValueError("제작 판본과 명세가 다릅니다.")
        ledger = self.db.execute(
            "SELECT manifest FROM builds WHERE signature=?", (signature,)
        ).fetchone()
        if not ledger or json.loads(ledger[0]) != manifest:
            raise ValueError("제작 원장과 명세가 다릅니다.")
        for name, expected in manifest.get("draft_hashes", {}).items():
            if digest((folder / name).read_bytes()) != expected:
                raise ValueError("제작 원고 또는 수학 검수 근거가 변경됐습니다.")
        return folder, manifest


def situation(spec: dict):
    kind = spec["family"]
    if kind in {"interval", "area"}:
        left = spec["axis"] - spec["left"]
        right = spec["right"] - spec["axis"]
        return kind, (left > right) - (left < right)
    return (kind,)


def problem_identity(item):
    if item.get("spec"):
        return digest(encoded(item["spec"]))
    prompt = compact(item["prompt"])
    return digest(encoded([prompt, compact(item["visual"])])) if item.get("visual") else prompt


def evaluate(items, scope=None, plans=None):
    evaluated = []
    seen = {}
    scope = bind_scope(scope or {})
    plans = plans or {}
    fingerprints = {item["id"]: reading_hash(item) for item in items}
    identities = {item["id"]: problem_identity(item) for item in items}
    current = {k: p for k, p in plans.items() if fingerprints.get(k) == p["reading_sha256"]}
    profiles = {item["id"]: teaching_profile(item, current.get(item["id"])) for item in items}
    pending = sum(p is None for p in profiles.values())
    for item in items:
        spec = item["spec"]
        key = item["id"]
        plan = current.get(key)
        rec = {**item, "numeric": False, "deep": False, "directions": [], "numeric_candidates": [],
               "numeric_reasons": [], "scope_warnings": [], "tier": 2, "numeric_tier": 2,
               "reading_sha256": fingerprints[key], "strengths": 0, "source_tier": 2}
        profile = profiles[key]
        if not profile or item.get("scan") or (key in plans and plan is None):
            reason = (
                "원문·도판 판독이 변경되어 현재 판본의 주제안을 다시 대조해야 한다."
                if key in plans and plan is None else "원면에서 수식·도판·문항 경계를 판독해야 한다."
                if item.get("scan")
                else "원문 풀이와 주평가 단원, 비교할 심화 방향을 주제안에 등록해야 한다."
            )
            rec.update(
                status="판단 대기",
                reason=reason,
                difficulty=None,
                centrality=None,
                rarity=None,
                potential=None,
            )
            evaluated.append(rec)
            continue
        rec.update(profile)
        if plan and plan.get("source_issue"):
            rec["source_issue"] = plan["source_issue"]
        try:
            if (scope.get("courses") and rec["course"] not in scope["courses"]) or (
                scope.get("units") and rec["unit"] not in scope["units"]
            ):
                raise ValueError(f"{rec['course']} · {rec['unit']}은 지정 범위 밖이다.")
            rec["scope_warnings"] = source_scope(item, profile, plan, scope)
        except ValueError as exc:
            rec.update(status="시험 범위 확인", reason=str(exc), rarity=None)
            evaluated.append(rec)
            continue
        if plan and plan.get("source_issue"):
            rec.update(status="원문 확인", reason=plan["source_issue"], rarity=None)
            evaluated.append(rec)
            continue
        identity = identities[key]
        if identity in seen:
            rec["alias_of"] = seen[identity]
        else:
            seen[identity] = item["id"]
        others = {
            identities[p["id"]]: p
            for p in items
            if identities[p["id"]] != identity
            and profiles[p["id"]]
            and profiles[p["id"]]["course"] == rec["course"]
        }
        same = [
            p["id"]
            for p in others.values()
            if (
                situation(p["spec"]) == situation(spec)
                if spec and p["spec"]
                else profiles[p["id"]]["group"] == rec["group"]
            )
        ]
        close = [
            p
            for p in others.values()
            if profiles[p["id"]]["group"] == rec["group"] and p["id"] not in same
        ]
        comparison = f"확인한 같은 과정의 고유 원문 {len(others)}개 중 같은 상황 {len(same)}개. 묶음에서 분석 대기 {pending}개."
        rarity = None
        if len(same) >= 2:
            rarity = [1, comparison + " 같은 조건과 핵심 판단이 반복된다."]
        elif len(others) >= 4 and close and pending == 0:
            nearest = close[0]
            label = {
                "composition": "양의 두 영점에 대응하는 네 실근",
                "ordered_roots": "크기순으로 배열한 네 근의 짝",
                "composition_preimages": "최종 출력이 0인 네 입력에서 안쪽 함수의 최솟값 복원",
                "folded_levels": "세 교점에서 역산하는 접점 높이",
                "interval": "열린 구간에서 두 근의 위치",
                "area": "반닫힌 구간에서 같은 넓이를 만드는 두 가로 길이",
            }
            ours = label.get((spec or {}).get("family"), rec["idea"])
            theirs = label.get(
                (nearest.get("spec") or {}).get("family"), profiles[nearest["id"]]["idea"]
            )
            rarity = [
                5 if not same else 3,
                comparison + f" 이 문항은 ‘{ours}’, 가까운 {nearest['ref']}번은 ‘{theirs}’를 판단한다.",
            ]
        rec.update(compared=len(others), similar_ids=same, rarity=rarity, rarity_evidence=comparison)
        options, numbers, reasons = candidates(item, profile, plan, scope)
        best = options[0] if options and options[0]["priority"] else None
        rec.update(directions=options, numeric_candidates=numbers, numeric_reasons=reasons,
                   deep=bool(best), numeric=bool(numbers))
        scores = [rec[k][0] for k in ("difficulty", "centrality", "rarity", "potential") if rec[k]]
        rec["strengths"] = sum(s >= 4 for s in scores)
        if not rec["numeric"] and not rec["deep"]:
            rec.update(tier=2, status="제작안 없음", reason=(options[0]["reason"] if options else
                       next(iter(reasons), "근거가 확인된 제작 방향이 없다.")))
        elif 5 in scores or rec["strengths"] >= 2:
            rec.update(tier=0, status="우선 추천", reason=rec["idea"])
        elif rec["strengths"] == 1:
            rec.update(tier=1, status="추가 후보", reason=rec["idea"])
        elif len(scores) == 4:
            rec.update(tier=2, status="후순위", reason="확인한 네 기준에서 두드러지는 강점이 없다.")
        else:
            rec.update(
                tier=3,
                status="판단 대기",
                reason="추천을 뒷받침할 만큼 확인된 강점과 비교 근거가 없다.",
            )
        rec["numeric_tier"] = rec["tier"] if numbers else 2
        rec["source_tier"] = rec["tier"]
        if best:
            rec["tier"] = min(rec["tier"], 2 - best["priority"])
            rec.update(status="우선 추천" if rec["tier"] == 0 else "추가 후보", reason=best["reason"])
        evaluated.append(rec)
    return evaluated


def eligible_directions(record, *, ready_only=False):
    return [p for p in record["directions"] if p["priority"] and (p.get("build") or not ready_only)]


def recommend(records, modes, limit, *, ready_only=False):
    tiers = {}
    for r in records:
        options = eligible_directions(r, ready_only=ready_only)
        if ("numeric" in modes and not r["numeric"]) or ("deep" in modes and not options):
            continue
        if modes == ["numeric"] or not options:
            rank = (r["numeric_tier"], 0)
        else:
            rank = (min(r["source_tier"], 2 - options[0]["priority"]), -options[0]["priority"])
        if rank[0] <= 1:
            tiers.setdefault(rank, []).append(r)
    chosen = []
    for tier in sorted(tiers):
        ordered = sorted(
            tiers[tier], key=lambda r: (-r["strengths"], -(r["centrality"][0] if r["centrality"] else 0))
        )
        seen = set()
        others = []
        for r in ordered:
            group = r["group"]
            if group in seen:
                others.append(r)
            else:
                chosen.append(r)
                seen.add(group)
        chosen.extend(others)
    unique = {}
    for row in chosen:
        unique.setdefault(problem_identity(row), row)
    return list(unique.values())[:limit]


def screen(job, modes, limit=None, *, plans=None, ready_only=False):
    stored = job.path / "심화주제안.json"
    incoming = read_json(plans) if plans is not None else None
    with job.db:
        if plans is not None:
            job.db.execute("BEGIN IMMEDIATE")
        items = job.items()
        if not items:
            raise ValueError("작업에 접수된 문항이 없습니다.")
        scope = bind_scope(job.scope())
        index = plan_index(read_json(stored), items) if stored.exists() else {}
        if plans is not None:
            index.update(plan_index(incoming, items, importing=True))
        all_items = evaluate(items, scope, index)
        if plans is not None:
            write_json(stored, {"items": list(index.values())})
    selected = recommend(all_items, modes, limit, ready_only=ready_only)
    directions = {}
    if modes != ["numeric"]:
        for row in selected:
            options = eligible_directions(row, ready_only=ready_only)
            if options:
                directions[row["id"]] = options[0]["key"]
    summary = {
        "scope": scope,
        "requested_modes": modes,
        "limit": limit,
        "ready_only": ready_only,
        "selected": [r["id"] for r in selected],
        "selected_directions": directions,
        "items": all_items,
    }
    write_json(job.path / "선별.json", summary)
    lines = [
        "# 문항 선별 결과",
        "",
        ("제작 가능 원번호 순서  " if ready_only else "추천 원번호 순서  ")
        + (", ".join(r["ref"] for r in selected) or "해당 없음"),
        "",
        "| 원번호 | 난이도 | 교과 핵심성 | 특이성 | 변형 가능성 | 숫자 | 심화 | 판정 |",
        "|---|---:|---:|---:|---:|---|---|---|",
    ]
    for r in all_items:
        marks = [
            str(r[k][0]) if r[k] else "유보"
            for k in ("difficulty", "centrality", "rarity", "potential")
        ]
        lines.append(
            "| "
            + " | ".join(
                [
                    r["ref"],
                    *marks,
                    "가능" if r["numeric"] else "—",
                    "가능" if r["deep"] else "—",
                    r["status"],
                ]
            )
            + " |"
        )
    for r in all_items:
        lines.extend(["", f"## {r['ref']}번", "", "문항 ID  " + r["id"], "", r["reason"]])
        lines.extend(["", "원문·도판 판독 SHA256  " + r["reading_sha256"]])
        if r.get("source_issue") and r["source_issue"] != r["reason"]:
            lines.extend(["", "원문 성립 확인  " + r["source_issue"]])
        for w in r["scope_warnings"]:
            lines.append(f"- 원문 확인 사항 · {w['location']} · {w['term']}")
        if r["directions"]:
            lines.extend(["", "### 심화 주제 비교", ""])
        if r["id"] in directions:
            lines.extend(["추천 방향  " + directions[r["id"]], ""])
        for p in r["directions"]:
            stage = "제작 가능" if p.get("build") and p["priority"] else "설계안" if p["priority"] else "선별 제외"
            lines.append(f"- **{p['status']} · {p['title']}** ({p['key']}, {stage})  {p['reason']}")
            if p.get("source_use"):
                lines.append(f"  - 원문 {p.get('source_step')}단계 · {p['source_use']}")
            if p.get("build_note"):
                lines.append(f"  - 원고 보완 · {p['build_note']}")
            for k, label in (("shortest_solution", "최단 풀이"), ("necessity", "조건·경계 점검"), ("alternative_check", "별해 점검")):
                if p.get(k):
                    lines.append(f"  - {label} · {p[k]}")
            for w in p["warnings"]:
                lines.append(f"  - 확인 사항 · {w['location']} · {w['term']}")
        lines.extend(f"- 숫자변형 범위 확인 · {s}" for s in r["numeric_reasons"])
        if r.get("alias_of"):
            lines.extend(["", "같은 수학 문항의 다른 입력  " + r["alias_of"]])
        for k, label in (
            ("difficulty", "난이도"),
            ("centrality", "교과 핵심성"),
            ("rarity", "특이성"),
            ("potential", "변형 가능성"),
        ):
            desc = (
                r[k][1]
                if r[k]
                else r.get("rarity_evidence", "근거 확인 대기")
                if k == "rarity"
                else "근거 확인 대기"
            )
            lines.extend(["", f"**{label}**  {desc}"])
    (job.path / "선별표.md").write_text("\n".join(lines) + "\n", encoding="utf8")
    return all_items, selected


def direct_records(records, selectors):
    result = []
    for key in selectors:
        matches = [r for r in records if key in (r["id"], r["ref"])]
        if len(matches) != 1:
            raise ValueError(
                f"원번호 {key!r}의 대상이 {len(matches)}개입니다. 선별표의 문항 ID로 지정하세요."
            )
        if matches[0] not in result:
            result.append(matches[0])
    return result


def make(job, selectors, top, numeric, deep):
    if min(numeric, deep) < 0 or numeric + deep == 0 or (top is not None and top < 1):
        raise ValueError("원문 수와 제작 수량을 확인하세요.")
    modes = [name for name, n in (("numeric", numeric), ("deep", deep)) if n]
    all_items, auto = screen(job, modes, top, ready_only=True)
    sources = auto
    allowed = {}
    requested_order = {}
    if selectors:
        sources = []
        counts = {"숫자변형": numeric, "심화변형": deep}
        keys = {value for row in all_items for value in (row["id"], row["ref"])}
        for selector in selectors:
            key, separator, mode = selector.rpartition(":")
            if selector not in keys and separator and mode in counts:
                if not counts[mode]:
                    raise ValueError(f"{mode} 제작 수량이 0입니다.")
                chosen = {mode}
            else:
                key, chosen = selector, set(counts)
            src = direct_records(all_items, [key])[0]
            if src["id"] not in allowed:
                sources.append(src)
                allowed[src["id"]] = set()
            allowed[src["id"]].update(chosen)
            for requested_mode in counts:
                if requested_mode in chosen:
                    requested_order.setdefault((src["id"], requested_mode), len(requested_order))
    if not sources:
        raise ValueError("요청 유형의 제작안이 있는 원문이 없습니다. 선별표를 확인하세요.")
    book = refresh(job.root)
    variants = []
    receipts = []
    evidence = []
    known = {problem_identity(r) for r in all_items}
    for src in sources:
        authored = src.get("editorial")
        directions = eligible_directions(src, ready_only=True)
        if authored and (src["numeric_candidates"] or directions):
            evidence.append(
                {
                    "id": src["id"],
                    "revision": src["revision"],
                    "ref": src["ref"],
                    "answer": authored["answer"],
                    "solution": authored["solution"],
                    "idea": src["idea"],
                    "course": src["course"],
                    **({"exam_name": authored["exam_name"]} if authored.get("exam_name") else {}),
                }
            )
        elif src.get("spec") and (src["numeric_candidates"] or directions):
            original_answer, _ = solution(src["spec"])
            from .verify import blind_solve

            if blind_solve(src["spec"])["answer"] != original_answer:
                raise ValueError("원문 검산 불일치")
            note = src["idea"]
            if src["spec"]["family"] == "composition":
                from .maths import shift_text

                center = src["spec"]["axis"] + src["spec"]["shift"]
                note = (
                    f"바깥 함수의 두 양의 영점에 대응하는 실근을 두 쌍으로 나누자. "
                    f"$y=f({shift_text(src['spec']['shift'])})$의 대칭축은 $x={center}$이므로 "
                    f"각 쌍의 합은 ${2 * center}$, 네 실근의 합은 ${original_answer}$이다."
                )
            evidence.append(
                {
                    "id": src["id"],
                    "revision": src["revision"],
                    "ref": src["ref"],
                    "answer": original_answer,
                    "idea": src["idea"],
                    "note": note,
                    "course": src["course"],
                }
            )
        for mode, count in (("숫자변형", numeric), ("심화변형", deep)):
            if not count or (selectors and mode not in allowed[src["id"]]):
                continue
            completed = 0
            index = 0
            numeric_indices = src["numeric_candidates"]
            while completed < count:
                index += 1
                if mode == "심화변형":
                    if index > len(directions):
                        break
                    selected_direction = directions[index - 1]
                    ordinal = selected_direction["build"][1]
                elif not numeric_indices or (authored and index > len(numeric_indices)):
                    break
                else:
                    ordinal = numeric_indices[index - 1] if authored else index
                use_authored = bool(authored) if mode == "숫자변형" else selected_direction["build"][0] == "editorial"
                if use_authored:
                    candidate = authored["variants"][ordinal - 1]
                    identity = compact(candidate["prompt"])
                    if identity in known:
                        continue
                    known.add(identity)
                    completed += 1
                    variants.append(
                        {
                            **candidate,
                            "id": f"{src['id']}/{mode}/{completed}",
                            "source_revision": src["revision"],
                            "source_ref": src["ref"],
                            "ordinal": completed,
                            "spec": {"family": "editorial"},
                            "reader_proof": authored["reviews"][f"q{ordinal}"],
                            **({"selection_key": selected_direction["key"]} if mode == "심화변형" else {}),
                            "manuscript_author": authored["author"],
                        }
                    )
                    continue
                plan = plan_variant(src["spec"], mode, ordinal) if src["spec"] else None
                if plan is None:
                    break
                spec, direction, difference = plan
                identity = digest(encoded(spec))
                if identity in known:
                    continue
                known.add(identity)
                answer, steps = solution(spec)
                next_choice = sum(bool(v.get("choice_label")) for v in variants) % 5
                raw, response = automatic_options(publication_text(spec), answer, next_choice)
                text, phrasing = book.polish(raw, course=src["course"])
                if recognize(text) != spec:
                    raise ValueError("발문에 적힌 수학 조건이 제작 조건과 일치하지 않습니다.")
                variants.append(
                    {
                        "id": f"{src['id']}/{mode}/{completed + 1}",
                        "source_revision": src["revision"],
                        "source_ref": src["ref"],
                        "mode": mode,
                        "ordinal": completed + 1,
                        "direction": direction,
                        "difference": difference,
                        **({"selection_key": selected_direction["key"]} if mode == "심화변형" else {}),
                        "spec": spec,
                        "prompt": text,
                        "answer": answer,
                        **generated_evidence(spec, mode, bool(response)),
                        **response,
                        "solution": steps,
                        **({"phrasing": phrasing} if phrasing else {}),
                    }
                )
                completed += 1
            shortage = (
                src["reason"]
                if src["status"] in {"시험 범위 확인", "원문 확인", "판단 대기", "제작안 없음"}
                else "추천 주제의 출제 원고를 작성·채택해야 합니다."
                if mode == "심화변형" and any(p["priority"] and not p.get("build") for p in src["directions"])
                else src["numeric_reasons"][0] if mode == "숫자변형" and src["numeric_reasons"]
                else "근거가 확인된 서로 다른 제작안이 부족합니다."
            )
            receipts.append(
                {
                    "source": src["id"],
                    "mode": mode,
                    "requested": count,
                    "prepared": completed,
                    "remaining": count - completed,
                    "reason": "" if completed == count else shortage,
                }
            )
    if not variants:
        write_json(job.path / "미완료수량.json", receipts)
        raise ValueError("검수할 수 있는 출제안이 없습니다. 미완료수량.json을 확인하세요.")
    if requested_order:
        variants.sort(key=lambda v: requested_order[(v["id"].rsplit("/", 2)[0], v["mode"])])
    used_sources = {v["id"].rsplit("/", 2)[0] for v in variants}
    evidence = [entry for entry in evidence if entry["id"] in used_sources]
    by_id = {s["id"]: s for s in sources}
    for entry in evidence:
        src = by_id[entry["id"]]
        entry.update(unit=src["unit"], original_prompt=src["prompt"], original_visual=src.get("visual", ""))
        if src.get("topic"):
            entry["topic"] = src["topic"]
    return save_build(job, evidence, variants, receipts, book)


def save_build(job, evidence, variants, receipts, book=None, *, configured_scope=None):
    from .commission import FORMAT, requests
    from .curriculum import bind_scope

    check_set(variants)
    by_id = {s["id"]: s for s in evidence}
    configured = job.scope() if configured_scope is None else configured_scope
    scope = bind_scope(configured, courses={s["course"] for s in evidence})
    warnings = {}
    for variant in variants:
        src = by_id[variant["id"].rsplit("/", 2)[0]]
        warnings[variant["id"]] = check_declared(src, variant, scope) + complexity_warnings(variant)
        check_design(variant)
        if variant["spec"]["family"] == "editorial":
            check_review(variant, variant["reader_proof"].get("quality_review"))
        elif variant["spec"]["family"] not in {"original", "collection"}:
            candidate = source_analysis(variant["spec"])
            if (candidate["course"], candidate["unit"]) != (src["course"], src["unit"]):
                raise ValueError("자동 변형의 교과 범위가 원문과 다릅니다.")
            if variant["mode"] == "심화변형" and candidate["topic"] != src.get("topic"):
                raise ValueError("자동 심화변형의 주평가 단원이 원문과 다릅니다.")
    # Bind the signature to actual manuscripts and implementation versions, not to a random seed.
    engine_hashes = {
        p.name: digest(p.read_bytes())
        for p in (
            Path(__file__).with_name(n)
            for n in (
                "maths.py",
                "paper.py",
                "paper_checks.py",
                "verify.py",
                "intake.py",
                "editorial.py",
                "workflow.py",
                "selection.py",
                "examphrases.py",
                "phrasebook.py",
                "wording.py",
                "commission.py",
                "standards.py",
                "quality.py",
                "curriculum.py",
                "exact.py",
                "creation.py",
                "resources.py",
            )
        )
    }
    local_forms = Path(__file__).with_name("local_readings.py")
    if local_forms.is_file():
        engine_hashes[local_forms.name] = digest(local_forms.read_bytes())
    packet_only = exchange_root() is not None
    if packet_only:
        from importlib.metadata import version

        engine_hashes["standalone_paper.py"] = digest(Path(__file__).with_name("standalone_paper.py").read_bytes())
        engine_hashes["python-hwpx"] = version("python-hwpx")
    if not packet_only:
        for rel in (
            "mathconceptdb/hwpx_package.py",
            "templates/hwpx/concept-v9.yaml",
            "templates/hwpx/base.hwpx",
            "templates/hwpx/equation.xml",
            "templates/hwpx/pic.xml",
            "templates/hwpx/tbl.xml",
        ):
            engine_hashes[rel] = digest((MATHDB / rel).read_bytes())
    payload = {
        "format": FORMAT,
        **({"handoff_format": "json"} if packet_only else {}),
        "editorial_standard": STANDARD,
        "quality_protocol": PROTOCOL,
        "review_guide": review_instructions({v["mode"] for v in variants}),
        "comparison_warnings": warnings,
        "sources": evidence,
        "variants": variants,
        "counts": receipts,
        "engine": engine_hashes,
        "scope": scope,
        **({"configured_scope": configured} if scope != configured else {}),
    }
    if book is not None:
        payload["phrasebook"] = {
            "revision": book.revision,
            "exams": book.stats["exams"],
            "phrases": len(book.entries),
            "files_to_check": len(book.issues),
        }
    figure_request, solution_request, comparison = requests(payload)
    signature = digest(encoded(payload))[:20]
    folder = job.path / "제작" / signature
    with job.db:
        job.db.execute("BEGIN IMMEDIATE")
        if folder.exists():
            manifest = read_json(folder / "제작명세.json")
            if manifest.get("signature") != signature or any(manifest.get(k) != v for k, v in payload.items()):
                raise ValueError("보관한 제작 명세가 해당 원고 판본과 다릅니다.")
            ledger = job.db.execute("SELECT manifest FROM builds WHERE signature=?", (signature,)).fetchone()
            if ledger and json.loads(ledger[0]) != manifest:
                raise ValueError("제작 원장과 저장된 명세가 다릅니다.")
            for name, expected in manifest["draft_hashes"].items():
                if digest((folder / name).read_bytes()) != expected:
                    raise ValueError(
                        "보존한 제작 원고가 외부에서 변경됐습니다. 새 판본으로 재검수하세요."
                    )
        else:
            folder.parent.mkdir(parents=True, exist_ok=True)
            with TemporaryDirectory(prefix=".work-", dir=folder.parent) as temp:
                stage = Path(temp)
                write_math_checks(stage, variants)
                write_json(stage / "원문비교.json", comparison)
                if figure_request["items"]:
                    write_json(stage / "그림제작소_의뢰.json", figure_request)
                else:
                    write_json(stage / "해설지작성_의뢰.json", solution_request)
                draft_hashes = {p.name: digest(p.read_bytes()) for p in stage.iterdir() if p.is_file()}
                manifest = {**payload, "signature": signature, "draft_hashes": draft_hashes}
                write_json(stage / "제작명세.json", manifest)
                stage.rename(folder)
        job.db.execute(
            "INSERT OR IGNORE INTO builds VALUES(?,?)", (signature, encoded(manifest).decode())
        )
        originals = [(s["id"], s["revision"]) for s in evidence if s.get("origin") == "creation"]
        if originals:
            job.db.execute("CREATE TABLE IF NOT EXISTS creations(id TEXT PRIMARY KEY, revision TEXT NOT NULL)")
            job.db.executemany("INSERT INTO creations VALUES(?,?) ON CONFLICT(id) DO UPDATE SET revision=excluded.revision", originals)
        write_json(job.path / "최근제작.json", {"signature": signature})
    return folder, manifest


def write_math_checks(stage, variants):
    packet = [{"id": str(i), "prompt": v["prompt"]} for i, v in enumerate(variants, 1)]
    write_json(stage / "문제전용.json", packet)
    automatic = []
    for question, variant in zip(packet, variants, strict=True):
        model = variant.get("verification")
        if "verify_script" in variant or (model is not None and not isinstance(model, dict)):
            raise ValueError("등록된 검산 방식과 수학 조건을 verification에 지정하세요.")
        kind = model.get("kind") if model is not None else None
        if model is not None and kind not in ("finite", "polynomial", "proof"):
            raise ValueError("등록되지 않은 자동 검산 방식입니다.")
        if kind == "proof":
            text_field(model, "reason")
        if recognize(question["prompt"]) or kind in ("finite", "polynomial"):
            automatic.append({**question, **({"verification": model} if model else {})})
        elif variant["mode"] in DESIGNED and kind != "proof":
            raise ValueError("자동 검산 범위 밖인 원고는 독립 논증을 사용하는 이유를 기록하세요.")
    write_json(stage / "자동검산_문제.json", automatic)
    run = subprocess.run(
        [sys.executable, "-B", "-X", "utf8", "-m", "probmaker.verify",
         str(stage / "자동검산_문제.json"), str(stage / "자동검산_결과.json")],
        cwd=Path(__file__).resolve().parents[1], capture_output=True, encoding="utf8", check=False,
    )
    if run.returncode:
        lines = run.stderr.strip().splitlines()
        raise ValueError("자동 수학 검산 실패 · " + (lines[-1] if lines else str(run.returncode)))
    computed = {r["id"]: r for r in read_json(stage / "자동검산_결과.json")}
    proofs = []
    for q, v in zip(packet, variants, strict=True):
        proof, reader = computed.get(q["id"]), v.get("reader_proof")
        for checked in (proof, reader):
            if checked and not answers_match(checked["answer"], v["answer"]):
                raise ValueError("새 발문에서 얻은 독립 답과 작성 답이 다릅니다.")
        row = {**(proof or reader or {}), "id": q["id"], "question_sha256": digest(q["prompt"].encode()),
               "automatic": proof is not None}
        if reader:
            row["reader_proof"] = reader
        if not proof:
            row["method"] = "독립 독자 논증" if reader else "해설지작성 독립 논증 대기"
            row["reason"] = (v.get("verification") or {}).get("reason", "자유 원고의 독립 풀이")
        proofs.append(row)
    write_json(stage / "독립검산.json", proofs)
