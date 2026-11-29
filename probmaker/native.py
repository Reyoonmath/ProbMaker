"""Native round trip, visual proof and immutable release of a reviewed edition."""

from __future__ import annotations

import os
import shutil
import subprocess
import uuid
from pathlib import Path

import pymupdf as fitz

from .commission import FORMAT, approved, sheet_name
from .files import digest, read_json, write_json
from .intake import compact
from .paper_checks import note_bindings, picture_hashes
from .resources import PROJECT, exchange_root

if exchange_root() is None:
    from .paper import document, inspect_package
else:
    from .standalone_paper import document, inspect_package


def current_inputs(job, manifest):
    active = {r["id"]: r["revision"] for r in job.items()}
    if any(s.get("origin") == "creation" for s in manifest["sources"]):
        active.update(job.db.execute("SELECT id,revision FROM creations"))
    if (
        any(active.get(r["id"]) != r["revision"] for r in manifest["sources"])
        or any(active.get(s["parent_id"]) != s["parent_revision"] for s in manifest["sources"] if s.get("parent_id"))
        or job.scope() != manifest.get("configured_scope", manifest["scope"])
    ):
        raise ValueError(
            "제작 후 원문 판본이나 시험 범위가 바뀌었습니다. 변경된 조건으로 다시 제작하세요."
        )


def roundtrip(folder: Path, jobs: list[dict]):
    default = (PROJECT / "tools" / "hancom.ps1" if exchange_root() is not None
               else PROJECT.parent / "Figure v1" / "figureprep" / "native_export.ps1")
    helper = Path(os.environ.get("PROBMAKER_HANCOM_EXPORT", default))
    if not helper.is_file():
        raise ValueError(f"한글 출력 도구를 찾을 수 없습니다: {helper}")
    request = folder / "한글요청.json"
    write_json(request, jobs)
    subprocess.run(
        [
            "powershell.exe",
            "-NoProfile",
            "-NonInteractive",
            "-ExecutionPolicy",
            "Bypass",
            "-File",
            str(helper),
            "-Request",
            str(request),
        ],
        cwd=folder,
        check=True,
        timeout=220,
    )
    for job in jobs:
        rec = read_json(Path(job["record"]))
        if rec.get("status") != "exported" or not Path(job["pdf"]).is_file():
            raise ValueError(f"한글 출력 실패: {rec.get('reason', rec)}")


def render(job, signature=None, *, note_gap_pt=9.5):
    folder, manifest = job.latest_build(signature)
    current_inputs(job, manifest)
    assets, solutions, return_keys = approved(job, manifest)
    proof_dir = folder / "지면" / uuid.uuid4().hex[:12]
    proof_dir.mkdir(parents=True)
    draft = proof_dir / "조판원고.hwpx"
    expected = document(draft, manifest["variants"], manifest["sources"], assets, solutions, note_gap_pt=note_gap_pt)
    sheet = sheet_name(manifest["variants"])
    jobs = [
        {
            "input": str(draft),
            "normalized": str(proof_dir / (name + ".hwpx")),
            "pdf": str(proof_dir / (name + ".pdf")),
            "record": str(proof_dir / (name + ".json")),
        }
        for name in (sheet,)
    ]
    roundtrip(proof_dir, jobs)
    files = {}
    pages = []
    for name in (sheet,):
        hwpx = proof_dir / (name + ".hwpx")
        pdf = proof_dir / (name + ".pdf")
        result = inspect_package(hwpx)
        if (
            list(map(compact, result["equations"])) != list(map(compact, expected["equations"]))
            or compact("".join(result["text"])) != compact("".join(expected["text"]))
            or result["figure_count"] != expected["figures"]
            or picture_hashes(hwpx) != expected["pictures"]
            or result["table_count"] != expected["tables"]
        ):
            raise ValueError(f"{name} 한글 재열기 전후에 문장·수식·도판·표의 구성이 달라졌습니다.")
        if _notes_key(note_bindings(hwpx)) != _notes_key(expected["notes"]):
            raise ValueError("한글 재열기 후 문항과 미주의 번호 또는 해설 연결이 달라졌습니다.")
        files[name] = {file.suffix: digest(file.read_bytes()) for file in (hwpx, pdf)}
        native = read_json(proof_dir / (name + ".json"))
        with fitz.open(pdf) as doc:
            if len(doc) != native["pages"] or not len(doc):
                raise ValueError("한글과 PDF의 쪽수가 다릅니다.")
            prefix = proof_dir / name
            poppler = shutil.which("pdftoppm")
            if poppler:
                subprocess.run(
                    [poppler, "-r", "135", "-png", str(pdf), str(prefix)], check=True, timeout=60
                )
            for i, page in enumerate(doc, 1):
                p = proof_dir / f"{name}-{i:0{len(str(len(doc)))}d}.png"
                if not poppler:
                    page.get_pixmap(matrix=fitz.Matrix(1.9, 1.9), alpha=False).save(p)
                if not p.is_file():
                    raise ValueError("검수용 페이지 이미지가 없습니다.")
                pages.append({"file": p.name, "sha256": digest(p.read_bytes()), "observation": ""})
    proof = {
        "format": FORMAT,
        "project_returns": return_keys,
        "endnotes": len(expected["notes"]),
        "note_gap_pt": note_gap_pt,
        "signature": manifest["signature"],
        "render": proof_dir.name,
        "files": files,
        "pages": pages,
    }
    write_json(proof_dir / "지면기록.json", proof)
    write_json(folder / "최근렌더.json", {"render": proof_dir.name})
    return proof_dir, proof


def compose(job, signature=None, *, note_gap_pt=9.5):
    folder, manifest = job.latest_build(signature)
    current_inputs(job, manifest)
    assets, solutions, _ = approved(job, manifest)
    path = folder / "조판" / uuid.uuid4().hex[:12] / (sheet_name(manifest["variants"]) + ".hwpx")
    path.parent.mkdir(parents=True)
    document(path, manifest["variants"], manifest["sources"], assets, solutions, note_gap_pt=note_gap_pt)
    return path


def _notes_key(notes):
    def joined(tokens):
        parts = []
        for kind, text in tokens:
            normalized = compact(text)
            if parts and kind == "text" and parts[-1][0] == "text":
                parts[-1] = ("text", parts[-1][1] + normalized)
            else:
                parts.append((kind, normalized))
        return parts
    return [(note["number"], joined(note["anchor"]), [joined(p) for p in note["paragraphs"]]) for note in notes]


def publish(job, review: Path, signature=None):
    folder, manifest = job.latest_build(signature)
    current_inputs(job, manifest)
    checked = read_json(review)
    token = checked.get("render", "")
    if len(token) != 12 or any(c not in "0123456789abcdef" for c in token):
        raise ValueError("검수 대상 렌더 ID가 올바르지 않습니다.")
    proof_dir = folder / "지면" / token
    proof = read_json(proof_dir / "지면기록.json")
    if proof["signature"] != manifest["signature"] or checked.get("signature") != proof["signature"]:
        raise ValueError("검수한 제작 판본이 다릅니다.")
    sheet = sheet_name(manifest["variants"])
    if proof.get("format") != FORMAT or set(proof["files"]) != {sheet}:
        raise ValueError("미주가 포함된 단일 문제지 지면을 다시 검수하세요.")
    _, _, current_returns = approved(job, manifest)
    if proof.get("project_returns") != current_returns or proof.get("endnotes") != len(manifest["variants"]):
        raise ValueError("프로젝트 회신 또는 미주가 변경되어 현재 지면으로 납품할 수 없습니다.")
    notes = checked.get("pages", [])
    if len(notes) != len(proof["pages"]):
        raise ValueError("모든 지면의 확인 기록이 필요합니다.")
    for expected, observed in zip(proof["pages"], notes, strict=True):
        if (
            expected["file"] != observed.get("file")
            or expected["sha256"] != observed.get("sha256")
            or digest((proof_dir / expected["file"]).read_bytes()) != expected["sha256"]
            or not observed.get("observation", "").strip()
        ):
            raise ValueError("지면 판본과 확인 내용이 일치해야 합니다.")
    for name, hashes in proof["files"].items():
        for suffix, expected in hashes.items():
            if digest((proof_dir / (name + suffix)).read_bytes()) != expected:
                raise ValueError("검수 이후 납품할 파일이 바뀌었습니다.")
    parent = job.root / "output" / job.name
    released_files = {sheet: {".hwpx": proof["files"][sheet][".hwpx"]}}
    parent.mkdir(parents=True, exist_ok=True)
    with job.db:
        job.db.execute("BEGIN IMMEDIATE")
        base = "v-" + manifest["signature"][:8]
        out = parent / base
        attempt = 1
        while out.exists():
            previous = out / "납품기록.json"
            if (
                previous.is_file()
                and read_json(previous).get("render") == token
                and all(
                    (out / (name + suffix)).is_file()
                    and digest((out / (name + suffix)).read_bytes()) == expected
                    for name, hashes in released_files.items()
                    for suffix, expected in hashes.items()
                )
            ):
                return out
            attempt += 1
            out = parent / f"{base}-{attempt}"
        stage = parent / (".pending-" + uuid.uuid4().hex)
        stage.mkdir()
        for name, hashes in released_files.items():
            for suffix in hashes:
                shutil.copyfile(proof_dir / (name + suffix), stage / (name + suffix))
        write_json(
            stage / "납품기록.json",
            {
                **proof,
                "files": released_files,
                "pages": notes,
                "counts": manifest["counts"],
                "items": [
                    {
                        "number": i,
                        "id": v["id"],
                        "revision": v["source_revision"],
                        "answer": v["answer"],
                    }
                    for i, v in enumerate(manifest["variants"], 1)
                ],
            },
        )
        stage.rename(out)
    write_json(job.path / "최근납품.json", {"path": str(out), "signature": manifest["signature"]})
    return out
