"""Draw and review the PNGs for a figure commission in its own directory."""
from __future__ import annotations

import argparse
import math
import re
from functools import lru_cache
from io import BytesIO
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

from .commission import FIGURE, check_reply, fixed_file
from .files import digest, encoded, read_json, write_json

DPI = 360
SUPERSAMPLE = 2
INDEX = "도판목록.json"
PARABOLA_DESCRIPTION = re.compile(
    r"위로 열린 포물선 y=f\(x\), 서로 다른 두 양의 x절편, 대칭축 x=(?P<h>[1-9]\d*)\. "
    r"원점 O와 좌표축, y=f\(x\), 대칭축 점선과 (?P=h)만 표기한다\. "
    r"두 영점과 꼭짓점의 수치는 표시하지 않는다\."
)


def number(value):
    if type(value) not in (float, int) or not math.isfinite(value):
        raise ValueError("좌표·계수·크기는 유한한 JSON 수로 지정하세요.")
    return float(value)


def numbers(value, count):
    if not isinstance(value, list) or len(value) != count:
        raise ValueError(f"수 {count}개를 순서대로 쓰세요.")
    return tuple(number(v) for v in value)


def flag(data, key):
    value = data.get(key, False)
    if type(value) is not bool:
        raise ValueError(f"{key}에는 true 또는 false를 쓰세요.")
    return value


def fields(data, allowed):
    if not isinstance(data, dict):
        raise ValueError("작도 요소를 JSON 객체로 지정하세요.")
    extra = set(data).difference(allowed.split())
    if extra:
        raise ValueError("지원하지 않는 작도 항목: " + ", ".join(sorted(extra)))


def indexed_items(data):
    rows = data.get("items") if isinstance(data, dict) else None
    if not isinstance(rows, list):
        raise ValueError("items에 그림별 목록을 쓰세요.")
    result = {}
    for row in rows:
        key = row.get("id") if isinstance(row, dict) else None
        if not isinstance(key, str) or not key.strip() or key in result:
            raise ValueError("중복 없는 그림 id가 필요합니다.")
        result[key] = row
    return result


def load_request(path):
    data = read_json(path)
    if (not isinstance(data, dict) or data.get("project") != FIGURE or data.get("schema") != 1
            or data.get("request_sha256") != digest(encoded({k: v for k, v in data.items() if k != "request_sha256"}))):
        raise ValueError("그림제작소 의뢰의 종류·판본·SHA256을 확인하세요.")
    rows = indexed_items(data)
    if not rows:
        raise ValueError("도판이 있는 의뢰를 지정하세요.")
    for item in rows.values():
        prompt = item.get("prompt")
        if (not isinstance(prompt, str) or digest(prompt.encode("utf-8")) != item.get("question_sha256")
                or not isinstance(item.get("description"), str) or not 0 < number(item.get("width_mm")) <= 166):
            raise ValueError(f"{item['id']}의 발문 지문·작도 설명·인쇄 폭을 확인하세요.")
    return data


def default_spec(item):
    match = PARABOLA_DESCRIPTION.fullmatch(item["description"])
    if not match:
        raise ValueError(f"{item['id']}의 작도 좌표가 필요합니다. --spec으로 작도.json을 지정하세요.")
    h = number(int(match["h"]))
    # f(x) = (1.05/h)(x-h)² - 0.34h. Only the given symmetry value is labelled.
    return {
        "bounds": [-0.40*h, 2.70*h, -0.65*h, 1.12*h],
        "axes": True,
        "curves": [{"coefficients": [1.05/h, -2.10, 0.71*h]}],
        "segments": [{"ends": [[h, -0.56*h], [h, 1.02*h]], "style": "dashed"}],
        "labels": [
            {"at": [h, 0], "text": match["h"], "offset_mm": [0.9, -0.75], "anchor": "lt"},
            {"at": [2.05*h, 0.60*h], "text": "y=f(x)", "anchor": "lm"},
        ],
    }


def mm(value):
    return value * DPI * SUPERSAMPLE / 25.4


@lru_cache(maxsize=16)
def font(size, specified, korean):
    if specified:
        return ImageFont.truetype(specified, size)
    if korean:
        candidates = ("malgun.ttf", "AppleSDGothicNeo.ttc",
                      "/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc",
                      "/usr/share/fonts/truetype/nanum/NanumGothic.ttf")
    else:
        candidates = ("timesi.ttf", "DejaVuSerif-Italic.ttf", "Times New Roman Italic.ttf", "DejaVuSans.ttf")
    for name in candidates:
        try:
            return ImageFont.truetype(name, size)
        except OSError:
            continue
    if korean:
        raise ValueError("한글 글꼴을 찾을 수 없습니다. --font로 한글 TTF 또는 TTC를 지정하세요.")
    try:
        return ImageFont.load_default(size=size)
    except TypeError as error:  # Pillow 10.0 has only a small fixed-size fallback.
        raise ValueError("인쇄 글꼴을 찾을 수 없습니다. --font로 TTF 또는 TTC를 지정하세요.") from error


class Canvas:
    def __init__(self, spec, width_mm, font_file):
        fields(spec, "id bounds axes size_pt polygons segments curves points labels")
        self.left, self.right, self.bottom, self.top = numbers(spec.get("bounds"), 4)
        if not self.left < self.right or not self.bottom < self.top:
            raise ValueError("bounds에는 증가하는 x 범위와 증가하는 y 범위를 쓰세요.")
        width = max(1, round(width_mm * DPI / 25.4)) * SUPERSAMPLE
        self.padding = min(mm(2), width / 12)
        self.scale = (width - 1 - 2 * self.padding) / (self.right - self.left)
        if not math.isfinite(self.scale) or self.scale <= 0:
            raise ValueError("등비 작도를 위한 x 범위와 인쇄 폭을 확인하세요.")
        height_px = (self.top - self.bottom) * self.scale + 2 * self.padding + 1
        if not math.isfinite(height_px) or height_px <= 0 or width * height_px > 42_000_000:
            raise ValueError("등비 작도에 필요한 화상이 너무 큽니다. 좌표 범위와 인쇄 폭을 조정하세요.")
        height = max(1, math.ceil(height_px / SUPERSAMPLE)) * SUPERSAMPLE
        self.image = Image.new("L", (width, height), "white")
        self.draw = ImageDraw.Draw(self.image)
        self.font_file = font_file
        size = number(spec.get("size_pt", 8.5))
        if not 0 < size <= 72:
            raise ValueError("size_pt는 0보다 크고 72 이하인 인쇄 글자 크기입니다.")
        self.font_size = max(1, round(size * DPI * SUPERSAMPLE / 72))
        self.labels = []
        self.warnings = []

    def pixel(self, point):
        x, y = point
        return self.padding + (x - self.left) * self.scale, self.padding + (self.top - y) * self.scale

    def point(self, value):
        x, y = numbers(value, 2)
        if not (self.left <= x <= self.right and self.bottom <= y <= self.top):
            raise ValueError(f"좌표 ({x:g}, {y:g})가 bounds 밖에 있습니다.")
        return x, y

    def line(self, xy, width=0.32, ink=15):
        self.draw.line(xy, fill=ink, width=max(1, round(mm(width))), joint="curve")

    def axes(self):
        if self.bottom <= 0 <= self.top:
            end = self.pixel((self.right, 0))
            self.line([self.pixel((self.left, 0)), end], 0.20, 65)
            x, y = end
            self.draw.polygon([end, (x-mm(1.55), y-mm(0.45)), (x-mm(1.55), y+mm(0.45))], fill=65)
            self.labels.append(("x", (self.right, 0), (-0.6, -0.8), "rt"))
        else:
            self.warnings.append("x축(y=0)이 bounds 밖에 있습니다.")
        if self.left <= 0 <= self.right:
            end = self.pixel((0, self.top))
            self.line([self.pixel((0, self.bottom)), end], 0.20, 65)
            x, y = end
            self.draw.polygon([end, (x-mm(0.45), y+mm(1.55)), (x+mm(0.45), y+mm(1.55))], fill=65)
            self.labels.append(("y", (0, self.top), (0.9, -0.3), "lt"))
        else:
            self.warnings.append("y축(x=0)이 bounds 밖에 있습니다.")
        if self.left <= 0 <= self.right and self.bottom <= 0 <= self.top:
            self.labels.append(("O", (0, 0), (-0.7, -0.7), "rt"))

    def polygon(self, item):
        fields(item, "vertices fill")
        vertices = item.get("vertices")
        if not isinstance(vertices, list) or len(vertices) < 3:
            raise ValueError("다각형에는 둘레 순서로 세 꼭짓점 이상이 필요합니다.")
        pts = [self.pixel(self.point(value)) for value in vertices]
        if len(set(pts)) < 3:
            raise ValueError("다각형에는 서로 다른 꼭짓점 세 개 이상이 필요합니다.")
        if flag(item, "fill"):
            self.draw.polygon(pts, fill=225)
        self.line([*pts, pts[0]])

    def segment(self, item):
        fields(item, "ends style")
        ends = item.get("ends")
        if not isinstance(ends, list) or len(ends) != 2:
            raise ValueError("선분의 ends에는 양 끝점이 필요합니다.")
        start, end = (self.pixel(self.point(value)) for value in ends)
        style = item.get("style", "solid")
        if style == "solid":
            self.line([start, end])
        elif style == "dashed":
            x, y = start
            dx, dy = end[0] - x, end[1] - y
            length = math.hypot(dx, dy)
            distance = 0.0
            while distance < length:
                a, b = distance / length, min(distance + mm(0.9), length) / length
                self.line([(x+a*dx, y+a*dy), (x+b*dx, y+b*dy)], 0.19, 80)
                distance += mm(1.65)
        else:
            raise ValueError("선분 style에는 solid 또는 dashed를 쓰세요.")

    def curve(self, item):
        fields(item, "coefficients domain")
        cs = item.get("coefficients")
        if not isinstance(cs, list) or not cs:
            raise ValueError("다항함수 coefficients에 내림차순 계수를 쓰세요.")
        coefficients = [number(v) for v in cs]
        low, high = numbers(item["domain"], 2) if "domain" in item else (self.left, self.right)
        if low >= high:
            raise ValueError("그래프 domain의 왼쪽 끝은 오른쪽 끝보다 작아야 합니다.")
        low, high = max(low, self.left), min(high, self.right)
        if low >= high:
            raise ValueError("그래프 domain과 bounds의 x 범위가 겹치지 않습니다.")
        steps = max(2, math.ceil((high - low) * self.scale / SUPERSAMPLE))
        xs = [low + (high - low) * i / steps for i in range(steps + 1)]
        if len(coefficients) == 3 and coefficients[0]:
            vertex = -coefficients[1] / (2 * coefficients[0])
            if low < vertex < high:
                xs.append(vertex)
                xs.sort()
        visible = False
        path = []
        prior = None
        for x in xs:
            y = 0
            for coefficient in coefficients:
                y = y*x + coefficient
            if not math.isfinite(y):
                raise ValueError("다항식 계산 범위를 넘었습니다. 계수와 domain을 확인하세요.")
            if prior is not None:
                px, py = prior
                if max(y, py) >= self.bottom and min(y, py) <= self.top:
                    ya = min(self.top, max(self.bottom, py))
                    yb = min(self.top, max(self.bottom, y))
                    xa = px if ya == py else px + (x-px) * ((ya-py)/(y-py))
                    xb = x if yb == y else px + (x-px) * ((yb-py)/(y-py))
                    start, end = self.pixel((xa, ya)), self.pixel((xb, yb))
                    if path and path[-1] != start:
                        self.line(path, 0.36)
                        path = []
                    if not path:
                        path.append(start)
                    path.append(end)
                    visible = True
            prior = (x, y)
        if path:
            self.line(path, 0.36)
        if not visible:
            raise ValueError("그래프가 도판에 나타나지 않습니다. domain과 bounds를 확인하세요.")

    def label(self, item, *, point_label=False):
        key = "label" if point_label else "text"
        title = item.get(key)
        if not isinstance(title, str) or not title.strip() or "\n" in title:
            raise ValueError("표기에는 한 줄의 글자가 필요합니다.")
        offset = numbers(item.get("offset_mm", [1, 1] if point_label else [0, 0]), 2)
        anchor = item.get("anchor", "lb" if point_label else "mm")
        if not isinstance(anchor, str) or not re.fullmatch("[lmr][tmb]", anchor):
            raise ValueError("anchor는 좌·중·우(l/m/r)와 상·중·하(t/m/b) 글자 두 개입니다.")
        self.labels.append((title, self.point(item.get("at")), offset, anchor))

    def marker(self, item):
        fields(item, "at open label offset_mm anchor")
        x, y = self.pixel(self.point(item.get("at")))
        radius = mm(0.48)
        self.draw.ellipse((x-radius, y-radius, x+radius, y+radius),
                          fill=255 if flag(item, "open") else 15, outline=15, width=max(1, round(mm(0.18))))
        if "label" in item:
            self.label(item, point_label=True)

    def finish(self):
        labels, boxes = [], []
        for title, point, offset, anchor in self.labels:
            x, y = self.pixel(point)
            position = (x + mm(offset[0]), y - mm(offset[1]))
            has_hangul = re.search("[\u1100-\u11ff\u3130-\u318f\uac00-\ud7af]", title) is not None
            face = font(self.font_size, self.font_file, has_hangul)
            box = self.draw.textbbox(position, title, font=face, anchor=anchor)
            left, top, right, bottom = box
            if left < 0 or top < 0 or right > self.image.width or bottom > self.image.height:
                self.warnings.append(f"표기 '{title}'가 인쇄 범위를 벗어납니다.")
            clipped = (max(0, math.floor(left)), max(0, math.floor(top)),
                       min(self.image.width, math.ceil(right)), min(self.image.height, math.ceil(bottom)))
            if clipped[0] < clipped[2] and clipped[1] < clipped[3] and self.image.crop(clipped).getextrema()[0] < 110:
                self.warnings.append(f"표기 '{title}'의 글자 영역에 선 또는 점이 있습니다.")
            for name, (x0, y0, x1, y1) in boxes:
                if left < x1 and x0 < right and top < y1 and y0 < bottom:
                    self.warnings.append(f"표기 '{name}'과 '{title}'가 겹칩니다.")
            labels.append((position, title, face, anchor))
            boxes.append((title, box))
        for position, title, face, anchor in labels:
            self.draw.text(position, title, font=face, fill=0, anchor=anchor)
        scaled = self.image.resize((self.image.width // SUPERSAMPLE, self.image.height // SUPERSAMPLE),
                                   Image.Resampling.LANCZOS)
        out = BytesIO()
        scaled.save(out, format="PNG", dpi=(DPI, DPI))
        return out.getvalue(), self.warnings


def render(spec, width, font_file=None):
    canvas = Canvas(spec, width, font_file)
    def elements(key):
        values = spec.get(key, [])
        if not isinstance(values, list):
            raise ValueError(f"{key}에는 목록이 필요합니다.")
        return values
    for polygon in elements("polygons"):
        canvas.polygon(polygon)
    if flag(spec, "axes"):
        canvas.axes()
    for key, draw in (("segments", canvas.segment), ("curves", canvas.curve), ("points", canvas.marker)):
        for element in elements(key):
            draw(element)
    for label in elements("labels"):
        fields(label, "at text offset_mm anchor")
        canvas.label(label)
    if not canvas.labels and canvas.image.getextrema()[0] == 255:
        raise ValueError("좌표 범위 안에 그릴 축·도형·표기가 필요합니다.")
    return canvas.finish()


def image_name(index, fingerprint):
    return f"도판/{index:03d}-{fingerprint[:16]}.png"


def generate(packet, directory, spec_path, font_file):
    specs = {}
    if spec_path:
        source = read_json(spec_path)
        specs = indexed_items(source)
        if source.get("request_sha256", packet["request_sha256"]) != packet["request_sha256"]:
            raise ValueError("작도.json의 의뢰 SHA256이 다릅니다.")
        if set(specs).difference(q["id"] for q in packet["items"]):
            raise ValueError("작도.json에 현재 의뢰에 없는 그림 id가 있습니다.")
    rows = []
    for index, item in enumerate(packet["items"], 1):
        key = item["id"]
        spec = specs[key] if key in specs else default_spec(item)
        try:
            binary, warnings = render(spec, item["width_mm"], font_file)
        except ValueError as error:
            raise ValueError(f"{key}: {error}") from error
        fingerprint = digest(binary)
        name = image_name(index, fingerprint)
        target = (directory / name).resolve()
        if not target.is_relative_to(directory.resolve()):
            raise ValueError("도판 저장 경로가 현재 의뢰 폴더 밖에 있습니다.")
        fixed_file(target, binary)
        rows.append({k: item[k] for k in ("id", "question_sha256", "description", "width_mm")}
                    | {"file": name, "sha256": fingerprint, "warnings": warnings, "review": ""})
        print(f"{key}  {name}")
        for warning in warnings:
            print(f"  확인: {warning}")
    dest = directory / INDEX
    write_json(dest, {"project": FIGURE, "request_sha256": packet["request_sha256"], "items": rows})
    return dest


def review(packet, directory, notes_file):
    draft = check_reply(read_json(directory / INDEX), packet)
    notes = check_reply(read_json(notes_file), packet)
    results = []
    for index, item in enumerate(packet["items"], 1):
        key = item["id"]
        original, note = draft[key], notes[key]
        fingerprint = original.get("sha256")
        if (not isinstance(fingerprint, str) or not re.fullmatch("[0-9a-f]{64}", fingerprint)
                or note.get("sha256") != fingerprint or original.get("question_sha256") != item["question_sha256"]):
            raise ValueError(f"{key}의 의뢰·작도·검수 지문이 다릅니다.")
        name = image_name(index, fingerprint)
        path = (directory / name).resolve(strict=True)
        if not path.is_relative_to(directory.resolve()) or original.get("file") != name or digest(path.read_bytes()) != fingerprint:
            raise ValueError(f"{key}의 PNG 또는 파일 지문이 달라졌습니다.")
        opinion = note.get("review")
        if not isinstance(opinion, str) or not opinion.strip():
            raise ValueError(f"{key}의 PNG를 열어 확인한 검수 소견을 review에 쓰세요.")
        results.append({"id": key, "file": name, "sha256": fingerprint, "review": opinion.strip()})
    dest = directory / "결과.json"
    write_json(dest, {"project": FIGURE, "request_sha256": packet["request_sha256"], "items": results})
    return dest


def main(argv=None):
    parser = argparse.ArgumentParser(description="의뢰의 도판을 PNG로 작도하거나 검수 소견을 접수합니다.")
    parser.add_argument("request", type=Path, help="그림제작소 의뢰.json")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--spec", type=Path, help="그림 id별 선언형 작도.json")
    mode.add_argument("--review", type=Path, help="도판목록에 그림별 검수 소견을 채운 JSON")
    parser.add_argument("--font", help="작도에 사용할 TTF·TTC·OTF 글꼴 경로")
    args = parser.parse_args(argv)
    if args.review and args.font:
        parser.error("--font는 작도할 때 지정하세요.")
    try:
        packet = load_request(args.request)
        directory = args.request.resolve().parent
        output = (review(packet, directory, args.review) if args.review
                  else generate(packet, directory, args.spec, args.font))
        print(output)
    except (OSError, ValueError, OverflowError) as error:
        parser.exit(1, f"작도 오류: {error}\n")


if __name__ == "__main__":
    main()
