"""A project-local, incrementally parsed school-exam phrasebook shared by all creation jobs."""

from __future__ import annotations

import json
import re
import shutil
import sqlite3
import subprocess
from collections import defaultdict
from contextlib import closing
from dataclasses import dataclass, field
from pathlib import Path
from tempfile import TemporaryDirectory
from urllib.parse import quote
from xml.etree.ElementTree import ParseError
from zipfile import BadZipFile

from . import examphrases
from .standards import fixed_forms, normalize_prompt
from .files import digest, encoded, write_bytes
from .resources import exchange_root
from .wording import (
    CONDITION,
    JOINED_TASK,
    QUESTION,
    WORDINGS,
    apply_forms,
    editable_parts,
    final_clause,
    form_regex,
    question_targets,
    response_parts,
    response_requirements,
    topic_of,
)

INBOX = "학교시험_HWPX"
SHELF = "표현집"
REPORT = "발문_표현집.md"
STANDARDS = "발문_작성기준.md"
OLE_SIGNATURE = bytes.fromhex("d0cf11e0a1b11ae1")
READ_ERRORS = (OSError, BadZipFile, ParseError, ValueError, RuntimeError, EOFError, NotImplementedError)


def course_name(label):
    # Order matters: 공통수학1 must not be counted as 수학1.
    name = label.replace(" ", "").replace("Ⅱ", "2").replace("Ⅰ", "1")
    match = re.search(r"(?:공통수학|공수|미적분|수학)(?:II|I|[12])|확률과통계|미적분|기하|대수", name)
    return match[0].replace("공수", "공통수학").replace("II", "2").replace("I", "1") if match else ""


def legacy_documents(pending):
    """Read a batch of HWP containers as temporary HWPX snapshots, including misnamed files."""
    shell = shutil.which("powershell.exe")
    if not shell:
        return {key: (None, "구형 HWP 판독에는 한글이 설치된 Windows가 필요합니다.") for key in pending}
    with TemporaryDirectory(prefix="ProbMaker-exams-") as work:
        folder = Path(work)
        jobs = []
        for n, raw in enumerate(pending.values()):
            src = folder / f"{n}.hwp"
            src.write_bytes(raw)
            jobs.append({
                "input": str(src), "output": str(folder / f"{n}.hwpx"), "status": str(folder / f"{n}.txt"),
            })
        order = folder / "order.json"
        order.write_text(json.dumps(jobs, ensure_ascii=False), encoding="utf-8")
        tools = Path(__file__).resolve().parents[1] / "tools"
        helper = ([str(tools / "hancom.ps1"), "-ConvertLegacy"] if exchange_root() is not None
                  else [str(tools / "convert_legacy_exam.ps1")])
        failure = "한글에서 판독용 사본을 열 수 없습니다."
        try:
            subprocess.run(
                [shell, "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass", "-File",
                 *helper, "-Request", str(order)],
                capture_output=True, check=True, timeout=60 + 30 * len(jobs),
            )
        except (OSError, subprocess.SubprocessError) as exc:
            failure = f"한글 판독 작업 실패 ({type(exc).__name__})"
        result = {}
        for key, job in zip(pending, jobs, strict=True):
            status = Path(job["status"])
            message = status.read_text(encoding="utf-8-sig").strip() if status.is_file() else ""
            if message != "ok":
                result[key] = (None, f"한글 판독 실패 ({message})" if message else failure)
                continue
            try:
                result[key] = (examphrases.extract(Path(job["output"]).read_bytes()), None)
            except READ_ERRORS as exc:
                result[key] = (None, f"판독용 HWPX 본문 읽기 실패 ({type(exc).__name__})")
        return result


def corpus_documents(db, inbox, files, reader, stats, issues):
    keys, results, legacy = {}, {}, {}

    def cache_doc(key, doc):
        db.execute(
            "INSERT OR REPLACE INTO corpus VALUES(?,?,?)", (key, reader, json.dumps(doc, ensure_ascii=False))
        )
        stats["parsed"] += 1

    for path in files:
        name = path.relative_to(inbox).as_posix()
        try:
            data = path.read_bytes()
        except OSError as exc:
            issues.append((name, f"시험지 열기 실패 ({type(exc).__name__})"))
            continue
        key = digest(data)
        keys[name] = key
        binary = data.startswith(OLE_SIGNATURE)
        stats["legacy"] += int(binary)
        cached = db.execute("SELECT phrases FROM corpus WHERE hash=? AND reader=?", (key, reader)).fetchone()
        if cached:
            results[key] = (json.loads(cached[0]), None)
            stats["cached"] += 1
        elif binary:
            legacy[key] = data
        else:
            try:
                doc = examphrases.extract(data)
                results[key] = (doc, None)
                cache_doc(key, doc)
            except READ_ERRORS as exc:
                results[key] = (None, f"HWPX 본문 판독 실패 ({type(exc).__name__})")
    if legacy:
        converted = legacy_documents(legacy)
        for key, (doc, error) in converted.items():
            if not error:
                cache_doc(key, doc)
        results.update(converted)
    for name, key in keys.items():
        doc, error = results[key]
        if error:
            issues.append((name, error))
        else:
            db.execute("INSERT OR IGNORE INTO active VALUES(?)", (key,))
            yield name, doc


@dataclass
class Entry:
    role: str
    form: str
    topic: str
    text: str
    count: int = 0
    sources: dict[str, str] = field(default_factory=dict)


def table_cell(value):
    return str(value).replace("|", r"\|").replace("\n", " ").replace("<", "&lt;").replace(">", "&gt;")


def exam_link(example):
    filename, number = example.rsplit(" · ", 1)
    title = re.sub(r"^\[[^\]]+\]\s*", "", Path(filename).stem).replace("_", " ")
    number = number + "번" if re.search(r"\d$", number) and not number.startswith("문단") else number
    label = table_cell(f"{title} · {number}").replace("[", r"\[").replace("]", r"\]")
    return f"[{label}](../{INBOX}/{quote(filename, safe='/')})"


class Phrasebook:
    def __init__(self, entries, stats, issues, revision, schools, courses):
        self.entries = entries
        self.stats = stats
        self.issues = issues
        self.revision = revision
        self.schools = schools
        self.courses = courses
        self.forms = defaultdict(list)
        for entry in entries:
            for group in WORDINGS:
                if entry.role == group.role:
                    for form in group.forms:
                        if self.occurs(group.role, form, entry.text):
                            self.forms[group.label, form].append(entry)

    @staticmethod
    def occurs(role, form, text):
        matches = form_regex(form).finditer(text)
        return any(role != QUESTION or not text[m.end():].strip(" .!?。！？") for m in matches)

    def coverage(self, sources):
        return len({self.schools[s] for s in sources if s in self.schools}), len(sources)

    def reference(self, entry, local):
        sources = entry.sources.keys() & local
        example = next(k for k in entry.sources if not sources or k in sources)
        school_count, exam_count = self.coverage(entry.sources)
        return {
            "role": entry.role,
            "template": entry.text,
            "exam_count": exam_count,
            "school_count": school_count,
            "same_course_exams": len(sources),
            "example": entry.sources[example],
            "example_course": self.courses.get(example, ""),
        }

    def polish(self, prompt, *, course=""):
        if not self.entries:
            return normalize_prompt(prompt), {}
        body, _, form = response_parts(prompt)
        prefix, _, final = editable_parts(body)
        stem = (prefix + " " + final).strip()
        topic = topic_of(stem)
        targets = question_targets(final)
        requirements = response_requirements(final)
        compound_request = JOINED_TASK.search(final_clause(final))
        name = course_name(course)
        local = {s for s, c in self.courses.items() if name and c == name}

        def compatible(entry):
            return entry.role == CONDITION or (
                entry.form in (form, "미지정") and response_requirements(entry.text) == requirements
            )

        def score(rows):
            relevant = [e for e in rows if e.topic == topic]
            focused = [e for e in relevant if e.role == QUESTION and targets & question_targets(e.text)]
            support = []
            for pool in (focused, relevant, rows):
                ids = {src for e in pool for src in e.sources}
                support.extend(self.coverage(ids & local))
                support.extend(self.coverage(ids))
            return tuple(support)

        choices, used = {}, []
        required = fixed_forms(form)
        for group in WORDINGS:
            surface = final if group.role == QUESTION else stem
            present = [f for f in group.forms if self.occurs(group.role, f, surface)]
            if not present:
                continue
            candidates = []
            for f in group.forms:
                if group.label in required and f != required[group.label]:
                    continue
                rows = [e for e in self.forms[group.label, f] if compatible(e)]
                if "{amount}" in f or "{measure}" in f:
                    # Match the requested quantity and retain explicit multi-step work.
                    if compound_request:
                        continue
                    rows = [e for e in rows if e.form == form and targets == question_targets(e.text)]
                if rows:
                    candidates.append((score(rows), f in present, f, rows))
            if candidates:
                _, _, selected, rows = max(candidates, key=lambda v: v[:2])
                choices[group.label] = selected
                best = max(rows, key=lambda e: (score([e]), e.count))
                used.append({"usage": group.label, "form": selected, **self.reference(best, local)})
        result, changed = apply_forms(prompt, choices)
        result = normalize_prompt(result)
        # References also expose productive constructions outside the automatic equivalence groups.
        refs = []
        vocabulary = {w for w in examphrases.NOUNS if len(w) > 1 and w in stem}
        for role in (CONDITION, QUESTION):
            pool = [
                e
                for e in self.entries
                if e.role == role
                and compatible(e)
                and re.search(r"[가-힣]{2,}", e.text)
                and (role != QUESTION or not targets or targets & question_targets(e.text))
                and (e.topic == topic or any(w in e.text for w in vocabulary))
            ]

            def relevance(e):
                return (
                    e.topic == topic,
                    targets == question_targets(e.text) if role == QUESTION else False,
                    bool(e.sources.keys() & local),
                    sum(w in e.text for w in vocabulary),
                    self.coverage(e.sources.keys() & local),
                    self.coverage(e.sources),
                    e.count,
                )

            refs.extend(self.reference(e, local) for e in sorted(pool, key=relevance, reverse=True)[:2])
        return result, {
            "revision": self.revision,
            "course": name or course,
            "response_form": form,
            "applied": changed,
            "wordings": used,
            "references": refs,
        }

    def markdown(self):
        stats = self.stats
        lines = [
            "# 고등 내신 발문 표현집",
            "",
            f"입력 파일 {stats['files']}개 · 고유 시험지 {stats['exams']}개 · 학교명이 확인된 학교 {stats['schools']}곳 · 수집 문항 {stats['questions']}개 · 중복 파일 {stats['duplicates']}개 · 확인할 파일 {len(self.issues)}개",
            "",
            f"출제할 때는 [학교시험 발문 작성 기준]({STANDARDS})에서 물을 대상과 응답 방식에 맞는 용례를 먼저 찾을 수 있다.",
            "",
            "□는 수식·수치·고유 상황이 들어가는 자리다. 문항 문장이 같은 사본은 한 번만 센다. 학교 수는 파일명이나 상위 폴더에서 학교명을 읽을 수 있는 시험지를 기준으로 한다.",
        ]

        for role in (CONDITION, QUESTION):
            lines.extend(["", "## " + role, ""])
            entries = sorted(
                (e for e in self.entries if e.role == role),
                key=lambda e: (e.topic, e.form, -len(e.sources), -e.count, e.text),
            )
            if not entries:
                lines.append("수집된 표현이 없습니다.")
                continue
            totals = defaultdict(set)
            for e in entries:
                totals[e.text].update(e.sources)
            popular = sorted(
                (t for t in totals if re.search(r"조건|□의 |대하여|서로|상수|자연수|실수|과정|옳은|옳지|확률", t)),
                key=lambda t: (-len(totals[t]), t),
            )[:10]
            lines.extend(
                [
                    "여러 시험지에서 확인한 표현을 먼저 볼 수 있다.",
                    "",
                    "| 표현 | 시험지 수 |",
                    "|---|---:|",
                ]
            )
            lines.extend(f"| {table_cell(t)} | {len(totals[t])} |" for t in popular)
            lines.extend(
                [
                    "",
                    f"<details><summary>주제·형식별 전체 {len(entries)}개 항목</summary>",
                    "",
                    "| 주제 | 형식 | 표현 | 학교 수 | 시험지 수 | 등장 횟수 | 확인 위치 예 |",
                    "|---|---|---|---:|---:|---:|---|",
                ]
            )
            for e in entries:
                schools = {self.schools[s] for s in e.sources if s in self.schools}
                lines.append(
                    "| "
                    + " | ".join(
                        map(
                            table_cell,
                            (
                                e.topic,
                                e.form,
                                e.text,
                                len(schools),
                                len(e.sources),
                                e.count,
                                next(iter(e.sources.values())),
                            ),
                        )
                    )
                    + " |"
                )
            lines.extend(["", "</details>"])
        if self.issues:
            lines.extend(["", "## 수집 결과를 확인할 파일", ""])
            lines.extend(f"- {table_cell(name)} — {reason}" for name, reason in self.issues)
        return "\n".join(lines) + "\n"

    def standards(self):
        stats = self.stats
        lines = [
            "# 학교시험 발문 작성 기준",
            "",
            f"학교 {stats['schools']}곳의 시험지 {stats['exams']:,}개에서 문항 {stats['questions']:,}개의 조건문과 마지막 질문을 수집했다. "
            "새 문항과 변형에는 [문항 출제 공통기준](../docs/문항_출제_공통기준.md)을 우선 적용한다. 이 표현집은 실제 학교 용례를 보여 준다.",
            "",
            "## 조건을 제시할 때",
            "",
            "- 한 조건에 이어 바로 묻는 문장은 ‘…일 때, …’로 잇는다. 여러 조건을 함께 써야 하면 대상을 먼저 밝히고 ‘다음 조건을 만족시킨다.’ 뒤에 (가), (나)를 둔다.",
            "- 조건이 적용되는 범위를 드러낸다. 전체 실수에서 성립하면 ‘모든 실수 …에 대하여’, 서로 다른 해의 개수가 조건이면 ‘서로 다른 두 실근’처럼 쓴다. ‘모든’, ‘각각’, ‘서로 다른’, ‘적어도’와 개수는 원문의 뜻에 맞춰 결정한다.",
            "- 이름을 붙일 때는 대상과 기호를 함께 쓴다. 예를 들어 ‘이차방정식 …의 두 근을 …라 할 때’처럼 쓴다. ‘다항식 …를 …로 나누었을 때의 나머지’에서는 나누어지는 식과 나누는 식의 순서를 정확히 적는다.",
            "- 기호의 범위나 자료 사용 지시가 질문 뒤에 있으면 ‘(단, …)’ 또는 해당 지시문을 그 자리에 둔다. 표를 이용하는 문제에서도 학생이 구할 값은 마지막 질문에 명시한다.",
            "- 그래프와 그림을 한 문장으로 소개할 수 있다. 넓이가 어느 도형의 것인지 경계나 음영으로 특정하고, 선분 수와 색칠한 위치가 실제 도판과 일치하는지 확인한다.",
            "",
            "## 마지막 질문을 쓸 때",
            "",
            "- 5지선다형은 ‘…의 값은?’처럼 의문형으로, 단답형은 ‘…을 구하시오.’로 끝낸다. 단답형의 답은 1~999의 자연수 하나다.",
            "- 합답형은 ‘<보기>에서 옳은 것만을 있는 대로 고른 것은?’을 사용한다. 수치 선지는 오름차순으로 배치한다.",
            "- 여러 함수가 같은 값을 낼 때는 함수의 개수, 서로 다른 함숫값의 합, 각 함수에서 얻은 값의 합 중 무엇을 묻는지 확인한다. 매개변수가 여럿이면 먼저 고정할 값과 조건에 따라 셀 대상을 구분한다.",
            "- 원문에서 설명이나 증명을 요구했으면 학생이 같은 판단을 거쳐야 얻을 수 있는 하나의 수나 선택지를 묻는다. 연습할 개념·판단·아이디어를 실제 풀이에서 확인한다.",
            "",
            "## 시험지에서 확인한 용례",
            "",
            "□는 원문의 수식, 수치 또는 개별 대상을 가린 자리다. 아래 학교 수와 시험지 수는 같은 표현이 한 시험지에 여러 번 나와도 한 번만 센 결과다. 선택형과 서답형 질문은 해당 형식 안에서 센다.",
            "",
            "| 쓰임 | 수집한 표현 | 학교 수 | 시험지 수 | 확인 위치 예 |",
            "|---|---|---:|---:|---|",
        ]
        samples = [
            ("조건 나열", CONDITION, "", r"다음 조건을 만족시킨다"),
            ("전체 범위", CONDITION, "", r"모든 실수 □에 대하여"),
            ("근에 이름 붙이기", CONDITION, "", r"이차방정식 □의 □ 근을 □라 할 때"),
            ("나눗셈의 조건", CONDITION, "", r"다항식 □[을를] □[으]?로 나누었을 때의 나머지는"),
            ("기호의 뜻", CONDITION, "", r"단, □는 상수이다"),
            ("표 사용 지시", CONDITION, "", r"상용로그표를 이용하시오"),
            ("값 선택", QUESTION, "선택형", r"□의 값은\?"),
            ("값 쓰기", QUESTION, "서답형", r"□의 값을 구하시오\."),
            ("옳은 보기 모두 선택", QUESTION, "선택형", r"〈보기〉에서 옳은 것만을 있는 대로 고른 것은\?"),
        ]
        for label, role, form, pattern in samples:
            matches = defaultdict(dict)
            for entry in self.entries:
                if entry.role == role and (not form or entry.form == form) and re.fullmatch(pattern, entry.text):
                    matches[entry.text].update(entry.sources)
            if matches:
                wording = max(matches, key=lambda text: self.coverage(matches[text]))
                sources = matches[wording]
                school_count, exam_count = self.coverage(sources)
                example = next(iter(sources.values()))
                cells = (label, wording, school_count, exam_count)
                lines.append("| " + " | ".join(map(table_cell, cells)) + f" | {exam_link(example)} |")
        lines.extend([
            "",
            "## 변형문항에 적용하는 순서",
            "",
            "1. 과목과 단원을 확인하고, 원문이 준 조건과 학생이 스스로 찾아야 할 관계를 구분한다.",
            "2. 같은 응답 형식에서 물을 대상과 요구 동작이 일치하는 용례를 찾는다. 같은 과목·주제에서 여러 학교가 함께 쓴 표현을 우선 참고한다.",
            "3. 작성한 발문을 원문과 대조해 수식, 수량·범위, 보기의 참·거짓 방향과 선택 개수, 선택지의 유일성, 자연수 단답 여부를 확인한다. 본문의 빈칸 번호, 도판, 보기·선택지 및 단서를 새 발문에 맞춘다.",
            "",
            f"다른 표현과 원본 문항 번호는 [전체 발문 표현집]({REPORT})에서 확인할 수 있다.",
        ])
        return "\n".join(lines) + "\n"


def refresh(root: Path) -> Phrasebook:
    inbox, shelf = root / INBOX, root / SHELF
    inbox.mkdir(parents=True, exist_ok=True)
    shelf.mkdir(parents=True, exist_ok=True)
    reader = digest(
        b"".join(
            Path(__file__).with_name(n).read_bytes()
            for n in ("examphrases.py", "wording.py", "intake.py")
        )
    )
    entries, documents, issues, schools, courses = {}, set(), [], {}, {}
    stats = {"files": 0, "exams": 0, "questions": 0, "duplicates": 0, "parsed": 0, "cached": 0, "legacy": 0}
    with closing(sqlite3.connect(shelf / "색인.sqlite3", timeout=180)) as db, db:
        db.execute(
            "CREATE TABLE IF NOT EXISTS corpus(hash TEXT PRIMARY KEY, reader TEXT, phrases TEXT)"
        )
        db.execute("BEGIN IMMEDIATE")
        db.execute("CREATE TEMP TABLE active(hash TEXT PRIMARY KEY)")
        files = sorted(
            (
                p
                for p in inbox.rglob("*")
                if p.is_file() and p.suffix.lower() in {".hwpx", ".hwp"} and not p.name.startswith(("~", "."))
            ),
            key=lambda p: p.as_posix().casefold(),
        )
        stats["files"] = len(files)
        for name, doc in corpus_documents(db, inbox, files, reader, stats, issues):
            if not doc["questions"] or not doc["phrases"]:
                issues.append((name, "본문에서 마지막 질문을 확인할 수 없습니다."))
                continue
            if doc["identity"] in documents:
                stats["duplicates"] += 1
                continue
            documents.add(doc["identity"])
            school = re.search(r"([가-힣]+(?:고등학교|중학교))", name)
            if school:
                schools[doc["identity"]] = school[1]
            course = course_name(Path(name).stem) or course_name(str(Path(name).parent))
            if course:
                courses[doc["identity"]] = course
            stats["questions"] += doc["questions"]
            if doc["missed"]:
                issues.append((name, f"질문을 확인하지 못한 문항 또는 문단 {doc['missed']}개"))
            for role, form, topic, text, count, ref in doc["phrases"]:
                pk = role, form, topic, text
                if pk not in entries:
                    entries[pk] = Entry(*pk)
                entries[pk].count += count
                entries[pk].sources[doc["identity"]] = f"{name} · {ref}"
        db.execute("DELETE FROM corpus WHERE hash NOT IN (SELECT hash FROM active)")
        stats["exams"] = len(documents)
        stats["schools"] = len(set(schools.values()))
        revision = digest(encoded([reader, digest(Path(__file__).read_bytes()), sorted(documents), schools, courses]))[:20]
        book = Phrasebook(list(entries.values()), stats, issues, revision, schools, courses)
        for filename, manuscript in ((REPORT, book.markdown()), (STANDARDS, book.standards())):
            report = shelf / filename
            content = manuscript.encode("utf-8")
            if not report.exists() or report.read_bytes() != content:
                write_bytes(report, content)
    return book
