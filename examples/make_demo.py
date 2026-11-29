"""Create a synthetic source for the quick start."""

import argparse
from pathlib import Path

import pymupdf


def write_demo(path):
    path.parent.mkdir(parents=True, exist_ok=True)
    with pymupdf.open() as pdf:
        page = pdf.new_page()
        lines = (
            "1. 이차방정식 x^2-22x+k=0의 서로 다른 두 실근이 모두",
            "8<x<16을 만족시키는 정수 k의 개수를 구하시오.",
        )
        for index, line in enumerate(lines):
            page.insert_text((45, 70 + 24 * index), line, fontname="korea", fontsize=12)
        with path.open("xb") as destination:
            destination.write(pdf.tobytes())


def write_graph_demo(path):
    from hwpx import HwpxDocument

    path.parent.mkdir(parents=True, exist_ok=True)
    doc = HwpxDocument.new()
    doc.add_paragraph(
        "1. 최고차항의 계수가 양수인 이차함수 y=f(x)의 그래프는 대칭축이 x=11이고, "
        "x축과 만나는 서로 다른 두 점의 x좌표는 모두 양수이다. "
        "방정식 (f∘f)(x+4)=0의 서로 다른 모든 실근의 합을 구하시오."
    )
    with path.open("xb") as destination:
        doc.save(destination)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    parser.add_argument("--graph", action="store_true", help="그래프가 있는 변형을 만드는 연습용 HWPX")
    args = parser.parse_args()
    (write_graph_demo if args.graph else write_demo)(args.output)
