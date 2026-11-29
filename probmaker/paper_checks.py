"""Shared equation formatting and checks on the actual HWPX package."""

import re
from xml.etree import ElementTree as ET
from zipfile import ZipFile

from .files import digest


def tag(name):
    prefix, local = name.split(":", 1)
    uri = {"hp": "paragraph", "hc": "core"}[prefix]
    return "{http://www.hancom.co.kr/hwpml/2011/" + uri + "}" + local


def formula(text: str) -> str:
    value = text.replace("∘", " circ ").replace("≤", " <= ").replace("≥", " >= ").replace("−", "-")
    # Hancom reads the whole unseparated expression after ^ as a superscript.
    value = re.sub(r"\^([+-]?\d+(?:\.\d+)?)", r"^{\1} ", value)
    # LEFT and RIGHT must be separate tokens, including after an implicit factor such as x.
    value = re.sub(
        r"(?:\bLEFT\s*)?\|\s*([^|]+?)\s*(?:\bRIGHT\s*)?\|",
        r" LEFT | \1 RIGHT | ",
        value,
        flags=re.IGNORECASE,
    )
    # 한글은 붙여 쓴 부등호와 음수 부호를 왼쪽 화살표로 인식한다.
    return re.sub(r"<-(\{[0-9]+\}\s+over\s+\{[0-9]+\}|[0-9]+)", r"< {-\1}", value)


def runs(line: str) -> list[dict]:
    if line.count("$") % 2:
        raise ValueError("열린 수식 구분자가 있습니다.")
    return [
        {"kind": "math", "script": formula(value), "source": value}
        if i % 2
        else {"kind": "text", "text": value}
        for i, value in enumerate(line.split("$"))
        if value
    ]


def note_bindings(path):
    """Each numbered endnote must belong to one question paragraph, and retain its own text and math."""
    with ZipFile(path) as package:
        section = ET.fromstring(package.read("Contents/section0.xml"))
    bindings = []
    for par in section.findall(tag("hp:p")):
        notes = par.findall("./" + tag("hp:run") + "/" + tag("hp:ctrl") + "/" + tag("hp:endNote"))
        if len(notes) > 1:
            raise ValueError("한 발문에 둘 이상의 미주가 연결되었습니다.")
        for note in notes:
            sub = note.find(tag("hp:subList"))
            if sub is None:
                raise ValueError("미주 본문이 없습니다.")
            markers = [m.get("num") for m in sub.iter(tag("hp:autoNum")) if m.get("numType") == "ENDNOTE"]
            if markers != [note.get("number")]:
                raise ValueError("본문 참조 번호와 미주 번호가 다릅니다.")
            # Bind the prose and equations in their actual reading order in both the anchor and note.
            def tokens(node):
                output = []
                def visit(n):
                    if n.tag == tag("hp:endNote"):
                        return
                    if n.tag in (tag("hp:t"), tag("hp:script")) and n.text and n.text.strip():
                        output.append(("eq" if n.tag == tag("hp:script") else "text", n.text.strip()))
                    for c in n:
                        visit(c)
                visit(node)
                return output
            bindings.append({"number": int(markers[0]), "anchor": tokens(par),
                             "paragraphs": [tokens(p) for p in sub.findall(tag("hp:p"))]})
    return bindings


def picture_hashes(path):
    with ZipFile(path) as package:
        manifest = ET.fromstring(package.read("Contents/content.hpf"))
        section = ET.fromstring(package.read("Contents/section0.xml"))
        href = {n.get("id"): n.get("href") for n in manifest.iter() if n.get("href")}
        return [digest(package.read(href[img.get("binaryItemIDRef")]))
                for pic in section.iter(tag("hp:pic")) for img in pic.iter(tag("hc:img"))]
