"""Locate question bodies and preserve original evidence for PDF, HWPX and images."""

from __future__ import annotations

import re
import unicodedata
from pathlib import Path
from xml.etree import ElementTree as ET
from zipfile import ZipFile

import pymupdf as fitz

from .files import digest, read_json
from .maths import check_spec, problem_text, publication_text
from .standards import split_options
from .wording import canonical_wording

try:
    from .local_readings import recognize_local
except ModuleNotFoundError as exc:
    if exc.name != __package__ + ".local_readings":
        raise
    recognize_local = None

NUMBER = re.compile(
    r"^\s*(?:(선택형|객관식|단답형|서술형|논술형)\s*)?(?:문항\s*)?(\d{1,3})\s*(?:[.)](?!\d)|번(?=\s|[.)]|$))\s*[.)]?\s*"
)
SHARED = re.compile(r"^\s*\[(\d+)\s*[~～–-]\s*(\d+)\]\s*(.*)")
APPENDIX = re.compile(
    r"^\s*[\[【(]?\s*(빠른\s*정답|정답\s*(?:(?:과|및)\s*해설|표)?|해설지)\s*[\]】)]?\s*$"
)
FORM = re.compile(r"^\s*(선택형|객관식|단답형|서술형|논술형)(?:\s*문항)?\s*$")
IMAGES = {".png", ".jpg", ".jpeg", ".webp"}
# Measured with native EquationCreate and PDF export in tools/probe_hancom_font.py.
# Other fonts and unmapped private-use glyphs remain available for visual reading.
HYHWP_EQ = {
    **dict(zip(range(0xE034, 0xE03E), "1234567890")),
    **dict(zip(range(0xE0E5, 0xE0FF), "abcdefghijklmnopqrstuvwxyz")),
    **dict(zip(range(0xE044, 0xE049), "()-=+")),
    0xE101: "|",
}


def compact(text: str) -> str:
    text = unicodedata.normalize("NFKC", text.replace("²", "^2")).replace("−", "-").replace("∘", "circ")
    text = re.sub(r"\b(?:left|right)\b", "", text, flags=re.IGNORECASE)
    return re.sub(r"[\s$`{}]+", "", text).replace("≤", "<=").lower()


def recognize(text: str, visual: str = "") -> dict | None:
    try:
        stem, _ = split_options(text)
    except ValueError:
        stem = text
    value = canonical_wording(compact(stem).replace("[그림]", ""))
    axis = re.search(r"대칭축(?:은|이)?(?:직선)?x=(-?\d+)", value)
    shifted = re.search(r"\(fcircf\)\(x([+-]\d+)?\)=0", value)
    if axis and shifted:
        axis_value = int(axis[1])
        if axis_value <= 0:
            return None
        shift = -int(shifted[1] or 0)
        for kind in ("composition", "ordered_roots"):
            spec = {"family": kind, "axis": axis_value, "shift": shift}
            if value in (compact(problem_text(spec)), canonical_wording(compact(publication_text(spec)))):
                return spec
    inputs = re.search(r"좌표는각각(-?\d+(?:,-?\d+){3})이다", value)
    four_roots = re.search(r"네실근은각각(-?\d+(?:,-?\d+){3})이다", value)
    single_zero = re.search(r"\(나\)g\((-?\d+)\)=0이다", value)
    if four_roots and single_zero:
        spec = {"family": "composition_zero", "inputs": list(map(int, four_roots[1].split(","))),
                "zero": int(single_zero[1])}
        if value == canonical_wording(compact(publication_text(spec))):
            try:
                check_spec(spec)
            except ValueError:
                return None
            return spec
    outer_axis = re.search(r"y=g\(x\)의대칭축(?:이|은)(?:직선)?x=(-?\d+)(?:일때|이다)", value)
    if inputs and outer_axis:
        spec = {
            "family": "composition_preimages",
            "inputs": [int(part) for part in inputs[1].split(",")],
            "outer_axis": int(outer_axis[1]),
        }
        if value in (compact(problem_text(spec)), canonical_wording(compact(publication_text(spec)))):
            try:
                check_spec(spec)
            except ValueError:
                return None
            return spec
    root = re.search(r"x\^2(?:([+-]\d*)x)?\+k=0", value)
    open_bounds = re.search(r"(-?\d+)<p<q<(-?\d+)", value)
    gap = re.search(r"q-p(?:geq|>=)(\d+)", value)
    if root and open_bounds and gap:
        coef = int(root[1] + "1" if root[1] in {"+", "-"} else root[1] or "0")
        if coef % 2 == 0 and int(gap[1]) % 2 == 0:
            spec = {"family": "root_gap", "axis": -coef // 2, "left": int(open_bounds[1]),
                    "right": int(open_bounds[2]), "radius": int(gap[1]) // 2}
            if value == canonical_wording(compact(publication_text(spec))):
                try:
                    check_spec(spec)
                except ValueError:
                    return None
                return spec
    limits = re.search(r"(-?\d+)<x<(-?\d+)", value)
    if root and limits:
        coef = int(root[1] + "1" if root[1] in {"+", "-"} else root[1] or "0")
        if coef % 2 == 0:
            spec = {
                "family": "interval",
                "axis": -coef // 2,
                "left": int(limits[1]),
                "right": int(limits[2]),
            }
            if value in (compact(problem_text(spec)), canonical_wording(compact(publication_text(spec)))):
                return spec
    m = re.search(r"최솟값이(-?\d+)인", value)
    b = re.search(r"y=\|f\(x\)-(\d+)\|", value)
    total = re.search(r"좌표의합이(-?\d+)일때", value)
    if m and b and total:
        spec = {
            "family": "folded_levels",
            "minimum": int(m[1]),
            "offset": int(b[1]),
            "sum_x": int(total[1]),
        }
        if value in (compact(problem_text(spec)), canonical_wording(compact(publication_text(spec)))):
            return spec
    perimeter = re.search(r"둘레가(\d+)인직사각형", value)
    window = re.search(r"(-?\d+)<x<=(-?\d+)", value)
    if perimeter and window and int(perimeter[1]) % 4 == 0:
        spec = {
            "family": "area",
            "axis": int(perimeter[1]) // 4,
            "left": int(window[1]),
            "right": int(window[2]),
        }
        if value in (compact(problem_text(spec)), canonical_wording(compact(publication_text(spec)))):
            return spec
    if recognize_local is not None:
        spec = recognize_local(value, visual)
        if spec is not None:
            try:
                check_spec(spec)
            except ValueError:
                return None
            return spec
    return None


def source_rows_hwpx(path, *, mark_equations=False):
    rows = []

    def local(node):
        return node.tag.rsplit("}", 1)[-1]

    with ZipFile(path) as z:
        sections = sorted(
            (n for n in z.namelist() if re.fullmatch(r"Contents/section\d+\.xml", n)),
            key=lambda n: int(re.search(r"\d+", n)[0]),
        )
        if not sections:
            raise ValueError("HWPX 본문 구역이 없습니다.")

        def paragraph(node, loc):
            buffer = []

            def flush():
                if any(v.strip() for v in buffer):
                    rows.append(("".join(buffer), loc, False))
                buffer.clear()

            def visit(e):
                name = local(e)
                if name in {
                    "endNote",
                    "footNote",
                    "secPr",
                    "linesegarray",
                    "header",
                    "footer",
                    "shapeComment",
                }:
                    if name == "endNote":
                        marker = next(
                            (n for n in e.iter() if local(n) == "autoNum" and n.get("num")), None
                        )
                        if marker is not None and not any(v.strip() for v in buffer):
                            buffer.append(marker.get("num") + ". ")
                    return
                if name == "tbl":
                    flush()
                    for row_no, row in enumerate((n for n in e if local(n) == "tr"), 1):
                        for col_no, cell in enumerate((n for n in row if local(n) == "tc"), 1):
                            for sub in (n for n in cell if local(n) == "subList"):
                                for k, p in enumerate((n for n in sub if local(n) == "p"), 1):
                                    paragraph(p, {**loc, "cell": [row_no, col_no], "cell_paragraph": k})
                    return
                if name == "equation":
                    script = next((s.text or "" for s in e.iter() if local(s) == "script"), "")
                    buffer.append(f"${script}$" if mark_equations else script)
                elif name == "pic":
                    buffer.append(" [그림] ")
                elif name == "t":
                    buffer.append(e.text or "")
                    for child in e:
                        visit(child)
                        buffer.append(child.tail or "")
                elif name in {"lineBreak", "tab"}:
                    buffer.append(" ")
                else:
                    for child in e:
                        visit(child)

            visit(node)
            flush()

        for name in sections:
            for n, p in enumerate(ET.fromstring(z.read(name)), 1):
                if local(p) == "p":
                    paragraph(p, {"section": name, "paragraph": n})
    return rows, set(sections)


def pdf_rows(path: Path):
    tessdata = Path(__file__).resolve().parents[2] / "MathConceptDB" / "vendor" / "tessdata-fast"
    rows = []
    with fitz.open(path) as pdf:
        pages = len(pdf)
        for page_no, page in enumerate(pdf, 1):
            blocks = page.get_text("dict")["blocks"]
            scan = not any(
                b.get("type") == 0
                and any(s.get("text", "").strip() for ln in b["lines"] for s in ln["spans"])
                for b in blocks
            )
            if scan:
                try:
                    tp = page.get_textpage_ocr(
                        language="kor+eng", dpi=250, full=True, tessdata=str(tessdata)
                    )
                    blocks = page.get_text("dict", textpage=tp)["blocks"]
                except (RuntimeError, ValueError, OSError):
                    blocks = []
            fragments = []
            for block in blocks:
                if block.get("type") != 0:
                    continue
                for line in block["lines"]:
                    words = []
                    for span in line["spans"]:
                        word = span["text"]
                        if span["font"].split("+")[-1].lower() == "hyhwpeq":
                            word = word.translate(HYHWP_EQ)
                            if span.get("flags", 0) & 1 and word.strip().isdigit():
                                word = "^" + word
                        words.append(word)
                    value = "".join(words).strip()
                    if value:
                        fragments.append((fitz.Rect(line["bbox"]), value))
            width, height = page.rect.width, page.rect.height
            starts = [box.x0 / width for box, value in fragments if NUMBER.match(value)]
            split = any(x < 0.30 for x in starts) and any(0.45 < x < 0.75 for x in starts)
            columns = (
                [fragments]
                if not split
                else [
                    [f for f in fragments if f[0].x0 < width * 0.48],
                    [f for f in fragments if f[0].x0 >= width * 0.48],
                ]
            )
            if not fragments:
                rows.append(("[원면 판독 필요]", {"page": page_no, "box": [0, 0, 1, 1]}, True))
            for column in columns:
                lines = []
                for rect, value in sorted(column, key=lambda f: (f[0].y0, f[0].x0)):
                    mid = (rect.y0 + rect.y1) / 2
                    if lines and abs(mid - lines[-1][0]) < 3.5:
                        lines[-1][1].append((rect, value))
                    else:
                        lines.append((mid, [(rect, value)]))
                for _, parts in lines:
                    parts.sort(key=lambda pair: pair[0].x0)
                    box = fitz.Rect(parts[0][0])
                    for other, _ in parts[1:]:
                        box |= other
                    coords = [
                        round(max(0, min(1, v)), 5)
                        for v in (box.x0 / width, box.y0 / height, box.x1 / width, box.y1 / height)
                    ]
                    rows.append((" ".join(s for _, s in parts), {"page": page_no, "box": coords}, scan))
    return rows, pages


def split_items(rows):
    items, prefix, shared = [], [], []
    current = group = None
    form = ""
    for value, loc, uncertain in rows:
        line = value.strip()
        if APPENDIX.fullmatch(line) or re.search(r"\[\s*빠른\s*정답\s*\]\s*$", line):
            break
        if FORM.fullmatch(line):
            form = FORM.fullmatch(line)[1]
            current = group = None
            continue
        if re.match(r"^답\s*_+\s*$", line) or line in {"고등수학", "변형 연습문제"}:
            continue
        match = SHARED.match(line)
        if match:
            group = {
                "low": int(match[1]),
                "high": int(match[2]),
                "parts": [match[3]],
                "locations": [loc],
                "scan": uncertain,
                "form": form,
            }
            shared.append(group)
            current = None
            continue
        mark = NUMBER.match(line)
        if mark:
            group = None
            number = int(mark[2])
            current_form = mark[1] or form
            ref = f"{current_form} {number}" if current_form else str(number)
            current = {"ref": ref, "parts": [], "locations": [], "scan": False}
            for s in shared:
                if s["form"] in {"", current_form} and s["low"] <= number <= s["high"]:
                    current["parts"].extend(s["parts"])
                    current["locations"].extend(s["locations"])
                    current["scan"] |= s["scan"]
            items.append(current)
            line = line[mark.end() :]
        if group is not None:
            group["parts"].append(line)
            group["locations"].append(loc)
            group["scan"] |= uncertain
        elif current is not None:
            current["parts"].append(line)
            current["locations"].append(loc)
            current["scan"] |= uncertain
        else:
            prefix.append((line, loc, uncertain))
    if not items and prefix:
        items = [
            {
                "ref": "1",
                "parts": [v for v, _, _ in prefix],
                "locations": [p for _, p, _ in prefix],
                "scan": any(s for _, _, s in prefix),
            }
        ]
    seen = set()
    for item in items:
        if item["ref"] in seen:
            raise ValueError(
                "구분이 없는 원번호가 반복됩니다. 문면을 대조한 판독 파일로 각 원번호·영역을 지정하세요."
            )
        seen.add(item["ref"])
        item["prompt"] = " ".join(item.pop("parts")).strip()
        item["visual"] = ""
        item["spec"] = None if item["scan"] else recognize(item["prompt"])
    return items


def intake_file(path: Path, reading: Path | None = None):
    raw = path.read_bytes()
    key = digest(raw)
    ext = path.suffix.lower()
    if ext not in IMAGES | {".pdf", ".hwpx"}:
        raise ValueError("PDF, HWPX 또는 문항 이미지 파일을 지정하세요.")
    if reading:
        record = read_json(reading)
        if record.get("source_sha256", "").lower() != key:
            raise ValueError("판독 파일이 지정한 원본 해시와 다릅니다.")
        items = record["items"]
        if ext == ".pdf":
            with fitz.open(path) as pdf:
                pages = len(pdf)
        else:
            pages = 1
        if ext == ".hwpx":
            with ZipFile(path) as z:
                sections = set(z.namelist())
        for item in items:
            if not item.get("prompt", "").strip() or not item.get("locations"):
                raise ValueError("원번호마다 발문과 원면 위치 연결이 필요합니다.")
            for loc in item["locations"]:
                if ext == ".hwpx":
                    if loc.get("section") not in sections or int(loc.get("paragraph", 0)) < 1:
                        raise ValueError("HWPX 본문 위치가 잘못되었습니다.")
                else:
                    box = loc.get("box", [])
                    if (
                        not 1 <= loc.get("page", 0) <= pages
                        or len(box) != 4
                        or not (0 <= box[0] < box[2] <= 1 and 0 <= box[1] < box[3] <= 1)
                    ):
                        raise ValueError("원면 쪽 또는 상대 좌표가 잘못되었습니다.")
            parsed = recognize(item["prompt"], item.get("visual", ""))
            if item.get("spec") is not None and item["spec"] != parsed:
                raise ValueError(f"{item['ref']}번 판독문과 지정한 수학 조건이 일치하지 않습니다.")
            item["spec"] = parsed
            item["scan"] = False
    elif ext == ".hwpx":
        rows, _ = source_rows_hwpx(path)
        items = split_items(rows)
    elif ext == ".pdf":
        rows, _ = pdf_rows(path)
        items = split_items(rows)
    else:
        items = [
            {
                "ref": "1",
                "prompt": "",
                "visual": "",
                "spec": None,
                "scan": True,
                "locations": [{"page": 1, "box": [0, 0, 1, 1]}],
            }
        ]
    if not items or len({i["ref"] for i in items}) != len(items):
        raise ValueError("확인할 고유 문항 목록이 필요합니다.")
    for item in items:
        if item.get("spec"):
            check_spec(item["spec"])
    return key, items
