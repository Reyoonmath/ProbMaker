"""Typeset a question sheet with editable Hancom equations and numbered endnotes."""

import math
import re
from collections import Counter
from io import BytesIO
from itertools import groupby
from pathlib import Path
from xml.etree import ElementTree as ET
from zipfile import ZipFile

from PIL import Image
from hwpx import HwpxDocument

from .commission import sheet_name
from .files import write_bytes
from .paper_checks import note_bindings, picture_hashes, runs, tag
from .standards import MARKS, split_options


def inspect_package(path):
    with ZipFile(path) as archive:
        if archive.testzip() is not None:
            raise ValueError("HWPX 압축 항목을 읽을 수 없습니다.")
        section = ET.fromstring(archive.read("Contents/section0.xml"))
    return {
        "text": [node.text or "" for node in section.iter(tag("hp:t"))],
        "equations": [node.text or "" for node in section.iter(tag("hp:script"))],
        "figure_count": sum(1 for _ in section.iter(tag("hp:pic"))),
        "table_count": sum(1 for _ in section.iter(tag("hp:tbl"))),
    }


def append_line(doc, paragraph, text, *, size=11):
    for span in runs(text):
        if span["kind"] == "math":
            paragraph.add_equation(span["script"], font_size=size, font="HYhwpEQ")
        else:
            paragraph.add_run(span["text"], font="함초롬바탕", size=size)
    return paragraph


def picture(doc, paragraph, asset):
    data = Path(asset["path"]).read_bytes()
    with Image.open(BytesIO(data)) as image:
        width = round(asset["width_mm"] * 7200 / 25.4)
        height = round(width * image.height / image.width)
    paragraph.add_picture(doc.media.add_image(data, "png"), width=width, height=height)
    doc.styles.apply_paragraph_format(paragraph=paragraph, alignment="CENTER", spacing_after_pt=5)


def document(path, variants, sources, assets=(), solutions=None, *, note_gap_pt=9.5):
    if not variants or not math.isfinite(note_gap_pt) or note_gap_pt < 0:
        raise ValueError("조판할 문항과 미주 간격을 확인하세요.")
    doc = HwpxDocument.new(inherit_style=False)
    doc.page.setup(paper_size="A4", margins_mm={"left": 22, "right": 22, "top": 20, "bottom": 18})
    props = doc.sections[0].properties.element.find(tag("hp:endNotePr"))
    props.find(tag("hp:noteLine")).attrib.update({"length": "0", "type": "NONE"})
    props.find(tag("hp:noteSpacing")).set("betweenNotes", str(round(100 * note_gap_pt)))
    props.find(tag("hp:placement")).attrib.update({"place": "END_OF_DOCUMENT", "beneathText": "1"})
    heading = doc.add_paragraph()
    heading.add_run(sheet_name(variants), font="맑은 고딕", size=18, bold=True)
    doc.styles.apply_paragraph_format(paragraph=heading, spacing_after_pt=13)
    for number, variant in enumerate(variants, 1):
        stem, options = split_options(variant["prompt"])
        lines = stem.splitlines()
        anchor = doc.add_paragraph()
        doc.styles.apply_paragraph_format(paragraph=anchor, spacing_before_pt=12 if number > 1 else 0,
                                          page_break_before=number > 1 and number % 2 == 1)
        pictures = [asset for asset in assets if asset["number"] == number]
        if solutions is None:
            anchor.add_run(f"{number}. ", bold=True)
        else:
            reply = solutions[variant["id"]]
            note = doc.notes.add_endnote("  정답  ", paragraph=anchor)
            anchor.add_run("  ")
            prefix = reply.get("choice_label") or ""
            answer = str(reply["answer"])
            if variant.get("answer_format") != "text":
                answer = "$" + answer + "$"
            append_line(doc, note.body_paragraph, (prefix + "  " if prefix else "") + answer + variant.get("answer_unit", ""))
            for line in reply["solution"]:
                append_line(doc, note.add_paragraph(""), line)
            for asset in pictures:
                if asset["placement"] == "endnote":
                    picture(doc, note.add_paragraph(""), asset)
        append_line(doc, anchor, lines[0])
        labelled = any(re.match(r"^\s*\([가-하]\)\s", line) for line in lines[1:])
        whole_box = bool(variant.get("boxed_condition")) and not labelled
        for boxed, group in groupby(lines[1:], key=lambda line: whole_box or bool(re.match(r"^\s*\([가-하]\)\s", line))):
            if boxed:
                table = doc.add_table(rows=1, cols=1, width=round(162 * 7200 / 25.4))
                cell = table.cell(0, 0)
                for index, line in enumerate(group):
                    append_line(doc, cell.add_paragraph() if index else cell.paragraphs[0], line)
            else:
                for line in group:
                    append_line(doc, doc.add_paragraph(), line)
        for asset in pictures:
            if asset["placement"] == "problem":
                picture(doc, doc.add_paragraph(), asset)
        if options:
            for mark, option in zip(MARKS, options, strict=True):
                append_line(doc, doc.add_paragraph(), mark + "  " + option)
        else:
            line = doc.add_paragraph("답  __________________")
            doc.styles.apply_paragraph_format(paragraph=line, alignment="RIGHT", spacing_before_pt=14)
    if solutions is not None:
        end = doc.add_paragraph()
        end.add_run("정답과 해설", font="맑은 고딕", size=17, bold=True)
        doc.styles.apply_paragraph_format(paragraph=end, page_break_before=True, spacing_after_pt=6)
    stream = BytesIO()
    doc.save(stream)
    path = Path(path)
    write_bytes(path, stream.getvalue())
    inspection = inspect_package(path)
    notes = note_bindings(path)
    pictures = picture_hashes(path)
    expected = range(1, len(variants) + 1) if solutions is not None else ()
    if [n["number"] for n in notes] != list(expected):
        raise ValueError("문항과 실제 미주 번호가 다릅니다.")
    if Counter(pictures) != Counter(a["sha256"] for a in assets if solutions is not None or a["placement"] == "problem"):
        raise ValueError("HWPX에 삽입된 도판이 검수본과 다릅니다.")
    return {"text": inspection["text"], "equations": inspection["equations"], "figures": len(pictures),
            "pictures": pictures, "tables": inspection["table_count"], "notes": notes}
