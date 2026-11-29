"""School scope and required solution concepts against a pinned MathConceptDB outline."""
import json
import os
import re
import unicodedata
from collections import defaultdict
from functools import lru_cache
from pathlib import Path

from .files import digest, read_json
from .resources import MATHDB, enable_mathdb


def normalized(value):
    return "".join(unicodedata.normalize("NFKC", value).split()).casefold()


# These are search terms for named topics in the provider, not a second sequence.
TOPIC_TERMS = {
    "이차방정식의 근": ("판별식", "근과 계수의 관계"),
    "합의 법칙과 곱의 법칙": ("합의 법칙", "곱의 법칙"),
    "집합의 표현과 포함 관계": ("부분집합", "포함 관계"),
    "집합의 연산": ("합집합", "교집합", "차집합", "여집합"),
    "명제와 조건": ("진리집합",),
    "명제의 관계와 증명": ("필요조건", "충분조건", "귀류법", "대우"),
    "함수와 대응": ("일대일함수", "일대일대응"),
    "합성함수와 역함수": ("함수의 합성", "합성함수", "역함수"),
    "유리식과 유리함수": ("유리식", "유리함수"),
    "무리식과 무리함수": ("무리식", "무리함수"),
    "등차수열": ("공차", "등차중항"),
    "등비수열": ("공비", "등비중항"),
    "수열의 합": ("시그마", "합의 기호"),
    "귀납적 정의와 수학적 귀납법": ("점화식", "수학적 귀납법"),
    "로그와 상용로그": ("로그", "상용로그"),
    "함수의 극한": ("극한", "좌극한", "우극한"),
    "수열의 수렴과 발산": ("수열의 극한", "수열의 수렴", "수열의 발산"),
    "위치벡터와 성분": ("벡터의 성분",),
    "미분계수와 미분가능성": ("미분계수", "미분가능성"),
    "도함수와 다항함수의 미분": ("도함수", "미분", "미분법"),
    "부정적분": ("적분",),
    "매개변수와 음함수의 미분": ("음함수의 미분", "매개변수함수의 미분"),
    "함수의 증감과 극값": ("극대", "극소", "극값"),
    "여러 가지 순열": ("중복순열", "같은 것이 있는 순열"),
    "급수와 등비급수": ("무한등비급수", "등비급수"),
}
EXCLUSION_FAMILIES = {
    "미분": ("도함수", "미분계수", "미분법", "미분가능", "미분"),
    "적분": ("부정적분", "정적분", "적분법", "적분"),
    "합성함수": ("합성함수", "함수의 합성"),
    "함수의합성": ("합성함수", "함수의 합성"),
}
SYMBOLS = (
    (re.compile(r"(?<![a-z0-9_])[fgh]\s*(?:∘|\\?circ)\s*[fgh](?![a-z0-9_])|(?<![a-z0-9_])[fgh]\s*\(\s*[fgh]\s*\(", re.IGNORECASE), "합성함수"),
    (re.compile(r"(?:[a-z]\s*['′’]+|[a-z]\s*(?:\\prime|\^\{?\\prime\}?))\s*\(", re.IGNORECASE), "도함수"),
    (re.compile(r"(?<![a-z])\\?lim(?![a-z])", re.IGNORECASE), "함수의극한"),
    (re.compile(r"(?<![a-z])\\?log(?![a-z])", re.IGNORECASE), "로그"),
    (re.compile(r"∫|(?<![a-z])\\?int(?![a-z])", re.IGNORECASE), "적분"),
    (re.compile(r"[Σ∑]|(?<![a-z])\\sum(?![a-z])"), "시그마"),
)
AMBIGUOUS = {"접선의기울기": "접선의 기울기", "접선의방정식": "접선의 방정식"}
GENERIC_TITLES = {"구간", "포물선", "기울기", "그래프", "합", "차", "평균", "성질", "연산", "조건", "증명", "활용", "매개변수",
                  "표현", "관계", "계산", "위치", "해석", "성분", "비율", "종속"}
NEGATED = re.compile(r"^(?:을|를|은|는|이|가|으로|로)?(?:대신|없이|(?:사용하|이용하|적용하|구하|계산하|쓰)지않|(?:구할|쓸)?필요(?:가)?없)")
OPTIONAL = re.compile(r"^(?:으로도|로도)(?:풀|구|확인|계산|검산)|^(?:을|를)(?:사용할|쓸|이용할)수도있")
STANDARD_CODE = re.compile(r"(?:10|12)[가-힣a-z0-9]+-?\d{2}-\d{2}")
COURSE_PREFIX = {"10공수1": "공통수학1", "10공수2": "공통수학2", "12대수": "대수", "12기하": "기하",
                 "12미적i": "미적분Ⅰ", "12미적ii": "미적분Ⅱ", "12확통": "확률과 통계"}


def labels(record, key):
    values = record.get(key, [])
    if not isinstance(values, list) or any(not isinstance(v, str) or not v.strip() for v in values):
        raise ValueError(f"{key}에는 비어 있지 않은 이름 목록이 필요합니다.")
    return values


def term_pattern(term):
    words = unicodedata.normalize("NFKC", term).casefold().split()
    pattern = r"\s*".join(map(re.escape, words))
    # 로그 in 프로그램, or across the word break in ‘표로 그린다’, is prose.
    return r"(?<![가-힣])" + pattern if words == ["로그"] else pattern


@lru_cache(maxsize=8)
def outline_index(root, snapshot):
    enable_mathdb()
    from mathconceptdb.curriculum import load
    from mathconceptdb.store import Store

    _, saved = load(Store(root), snapshot)
    return build_index(saved["outline"]["courses"])


def build_index(courses):
    topics, names, ranks = {}, defaultdict(list), {}
    patterns = set()
    for course in courses:
        name = course["name"]
        ranks[name] = course["solve_course_order"]
        for row in course["topics"]:
            title = row["topic"]
            topics[row["id"]] = (name, row["reference_order"], title)
            aliases = {title, *TOPIC_TERMS.get(title, ())}
            # The provider uses both paired titles and lists of concrete topic names.
            aliases.update(re.split(r"·|,\s*|(?:과|와|및)\s+", title))
            for spelling in aliases:
                alias = normalized(spelling)
                if len(alias) >= 2 and alias not in GENERIC_TITLES:
                    if row["id"] not in names[alias]:
                        names[alias].append(row["id"])
                    patterns.add((len(alias), term_pattern(spelling)))
    pattern = re.compile("|".join(p for _, p in sorted(patterns, reverse=True)) or r"(?!)")
    return topics, names, ranks, pattern


def local_outline():
    location = os.environ.get("PROBMAKER_OUTLINE")
    if not location:
        raise ValueError("이 판본을 검토한 단원표 JSON을 PROBMAKER_OUTLINE에 지정하세요.")
    return Path(location).read_bytes()


@lru_cache(maxsize=8)
def local_outline_index(raw):
    data = json.loads(raw.decode("utf-8-sig"))
    courses = data.get("courses") if isinstance(data, dict) else None
    if not isinstance(courses, list) or not courses:
        raise ValueError("단원표에는 courses 목록이 필요합니다.")
    owners, ids = set(), set()
    for course in courses:
        name = course.get("name") if isinstance(course, dict) else None
        if not isinstance(name, str) or not name.strip() or name in owners:
            raise ValueError("단원표의 과목명은 비어 있지 않고 고유해야 합니다.")
        owners.add(name)
        rows = course.get("topics")
        if type(course.get("solve_course_order")) is not int or not isinstance(rows, list) or not rows:
            raise ValueError(f"{name}에 과목 순서와 소단원 목록이 필요합니다.")
        for row in rows:
            if (not isinstance(row, dict) or type(row.get("reference_order")) is not int
                    or not all(isinstance(row.get(k), str) and row[k].strip() for k in ("id", "topic"))
                    or row["id"] in ids):
                raise ValueError(f"{name}의 소단원 ID, 이름과 순서를 확인하세요.")
            ids.add(row["id"])
    return build_index(courses)


def index_for(scope):
    snapshot = scope["curriculum_snapshot"]
    if snapshot.startswith("outline-sha256-"):
        raw = local_outline()
        if snapshot != "outline-sha256-" + digest(raw):
            raise ValueError("단원표가 이 작업에서 사용한 판본과 다릅니다.")
        index = local_outline_index(raw)
        if set(scope.get("courses", [])) - index[2].keys():
            raise ValueError("수업 범위의 과목이 지정한 단원표에 없습니다.")
        return index
    return outline_index(MATHDB, snapshot)


def resolve_limits(scope, index):
    topics, names, _, _ = index
    limits = {}
    legacy = defaultdict(list)
    unresolved = []
    entries = [(s, False) for s in labels(scope, "through_topics")]
    entries.extend((s.strip()[:-2].strip(), True) for s in labels(scope, "standards") if s.strip().endswith("까지"))
    for value, old in entries:
        course, sep, name = value.partition(":")
        choices = {course.strip()} if sep else set(scope.get("courses", []))
        name = (name if sep else value).strip()
        ids = [i for i, (_, _, title) in topics.items() if normalized(title) == normalized(name)]
        ids = [name] if name in topics else ids or names.get(normalized(name), [])
        candidates = [topics[i] for i in ids if not choices or topics[i][0] in choices]
        if len(candidates) != 1:
            if old:
                unresolved.append(value + "까지")
                continue
            raise ValueError(f"진도 상한 소단원을 하나로 특정하세요 (과목:소단원 또는 CU-ID): {value}")
        owner, order, title = candidates[0]
        if scope.get("courses") and owner not in scope["courses"]:
            if old:
                unresolved.append(value + "까지")
                continue
            raise ValueError(f"진도 상한의 과목이 수업 범위와 다릅니다: {value}")
        if old:
            legacy[owner].append((order, value + "까지"))
            continue
        if owner in limits and limits[owner] != order:
            raise ValueError(f"{owner}의 진도 상한이 둘 이상입니다: {title}")
        limits[owner] = order
    for owner, entries in legacy.items():
        orders = {order for order, _ in entries}
        if len(orders) == 1 and (owner not in limits or limits[owner] in orders):
            limits[owner] = orders.pop()
        else:
            unresolved.extend(name for _, name in entries)
    return limits, unresolved


def bind_scope(scope, *, courses=()):
    """Keep raw legacy settings intact and bind the provider revision for a new edition."""
    has_legacy_limit = any(v.strip().endswith("까지") for v in labels(scope, "standards"))
    if courses and not scope.get("courses") and not scope.get("through_topics") and not has_legacy_limit:
        scope = {**scope, "courses": sorted(set(courses))}
    if not any(scope.get(k) for k in ("courses", "through_topics", "standards", "achievement_standards", "curriculum_snapshot")):
        return scope
    version = scope.get("curriculum_version")
    if version and "2022" not in str(version):
        if scope.get("through_topics") or scope.get("curriculum_snapshot"):
            raise ValueError(f"소단원 순서를 적용할 수 있는 단원표는 2022 개정입니다: {version}")
        return scope
    identifier = scope.get("curriculum_snapshot")
    if not identifier:
        if os.environ.get("PROBMAKER_OUTLINE"):
            identifier = "outline-sha256-" + digest(local_outline())
        else:
            current = MATHDB / "references/solve-curriculum/current.json"
            if not current.is_file():
                raise ValueError("수업에 쓸 단원표를 PROBMAKER_OUTLINE에 지정하거나 MathConceptDB를 연결하세요.")
            identifier = read_json(current)["snapshot_id"]
    bound = {**scope, "curriculum_snapshot": identifier}
    resolve_limits(bound, index_for(bound))
    return bound


def standard_key(value):
    key = normalized(value).strip("[]")
    for prefix in COURSE_PREFIX:
        if re.fullmatch(re.escape(prefix) + r"-?\d{2}-\d{2}", key):
            return prefix + "-" + key[len(prefix):].lstrip("-")
    return key


def required_standards(scope):
    explicit = labels(scope, "achievement_standards")
    old_codes = [v for v in labels(scope, "standards") if STANDARD_CODE.fullmatch(standard_key(v))]
    return {standard_key(v) for v in [*explicit, *old_codes]}


def math_text(text):
    for regex, name in SYMBOLS:
        text = regex.sub(" " + name + " ", text)
    return unicodedata.normalize("NFKC", text).casefold()


def check_evidence(audit, scope, solution=(), prompt="", *, judgments=()):
    """Declared concepts and affirmative use in the submitted solution are required evidence."""
    declared_course = audit.get("course")
    scope = bind_scope(scope or {}, courses=[declared_course] if declared_course else [])
    configured_courses = scope.get("courses", [])
    course = declared_course or (configured_courses[0] if len(configured_courses) == 1 else "")
    requested = required_standards(scope)
    if requested:
        actual = {standard_key(v) for v in labels(audit, "achievement_standards")}
        if not actual or not actual <= requested:
            raise ValueError("직접 평가한 성취기준(achievement_standards)을 지정한 시험 범위와 대조하세요.")
        if any(code.startswith(prefix + "-") and owner != course
               for code in actual for prefix, owner in COURSE_PREFIX.items()):
            raise ValueError("직접 평가한 성취기준의 과목과 문항 과목이 다릅니다.")
    index = index_for(scope) if scope.get("curriculum_snapshot") else None
    limits, unresolved = resolve_limits(scope, index) if index else ({}, [])
    if limits and not configured_courses and course not in limits:
        raise ValueError("문항 과목이 지정한 소단원 진도 상한의 과목과 다릅니다.")
    exclusions = []
    for value in labels(scope, "forbidden_concepts"):
        key = normalized(value)
        for name in EXCLUSION_FAMILIES.get(key, (value,)):
            spelling = value if normalized(name) == key else name
            exclusions.append((name, re.compile(term_pattern(spelling)), value))
    warnings = []
    concepts = labels(audit, "concepts")
    rational_graph = any("유리함수" in normalized(term) for term in (audit.get("unit", ""), *concepts))
    uses_conic_property = rational_graph and any(re.search(r"초점|이심률|주축|켤레축|실축|허축|준선|쌍곡선의\s*표준형", text)
                              for text in [*concepts, *solution, *(v for _, v in judgments)])

    def warn(kind, term, location):
        row = {"kind": kind, "term": term, "location": location}
        if row not in warnings:
            warnings.append(row)

    for old in labels(scope, "standards"):
        if not STANDARD_CODE.fullmatch(standard_key(old)) and (not old.strip().endswith("까지") or not index):
            warn("legacy_standard", old, "기존 수업범위의 성취기준·상한 의미 확인")
    for old in unresolved:
        warn("legacy_standard", old, "기존 소단원 상한을 단원표에서 특정하기 어려움")

    def inspect(raw, location, required):
        value = math_text(raw)
        if location in ("사용 개념", "평가 단원"):
            value = normalized(value)
        def finding(term, suffix=""):
            suffix = normalized(suffix)
            if NEGATED.match(suffix):
                return
            if required and not (location not in ("사용 개념", "평가 단원") and OPTIONAL.match(suffix)):
                raise ValueError(f"지정한 시험 진도 밖의 개념입니다: {term} ({location})")
            warn("scope_term", term, location)

        for alias, pattern, forbidden in exclusions:
            for match in pattern.finditer(value):
                if normalized(alias) == "정적분" and value[:match.start()].endswith("부"):
                    continue
                finding(f"{alias} (제외 개념 {forbidden})", value[match.end():])
        for display in AMBIGUOUS.values():
            value, count = re.subn(term_pattern(display), " ", value)
            if count:
                warn("context", display, location)
        # A rectangular hyperbola is also the graph of a middle/high-school rational function.
        if rational_graph and not uses_conic_property and location not in ("사용 개념", "평가 단원"):
            value, count = re.subn(term_pattern("쌍곡선"), " ", value)
            if count:
                warn("context", "쌍곡선", location)
        if not index:
            return
        topics, names, ranks, pattern = index
        matches = [(names[normalized(m.group())], value[m.end():]) for m in pattern.finditer(value)]
        if raw in topics:
            matches = [([raw], "")]
        if location == "사용 개념" and limits and not matches and not any(t in normalized(raw) for t in AMBIGUOUS):
            warn("unmapped_concept", raw, location)
        for ids, suffix in matches:
            candidates = [topics[i] for i in ids]
            # A term may also describe mathematics already taught in an earlier course.
            if any(order <= limits.get(owner, float("inf"))
                   and (course not in ranks or ranks[owner] <= ranks[course])
                   for owner, order, _ in candidates):
                continue
            finding(candidates[0][2], suffix)

    unit = audit.get("unit", "")
    if index and (unit in index[0] or normalized(unit) in index[1]):
        inspect(unit, "평가 단원", True)
    for concept in concepts:
        inspect(concept, "사용 개념", True)
    for step, line in enumerate(solution, 1):
        inspect(line, f"풀이 {step}단계", True)
    for location, text in judgments:
        inspect(text, location, True)
    if prompt:
        inspect(prompt, "발문·선택지", False)
    return warnings
