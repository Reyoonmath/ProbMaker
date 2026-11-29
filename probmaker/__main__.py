from __future__ import annotations

import argparse
import sqlite3
import sys
from datetime import UTC, datetime
from pathlib import Path

from . import editorial
from .files import write_json
from .workflow import Job, direct_records, make, screen

PROJECT = Path(__file__).resolve().parents[1]


def main():
    parser = argparse.ArgumentParser(description="학교시험 문항 선별·변형과 수능형 창작 HWPX 제작")
    parser.add_argument("--root", type=Path, default=PROJECT, help="작업·납품 기록의 상위 폴더")
    sub = parser.add_subparsers(dest="action", required=True)
    phrases = sub.add_parser("phrases", help="학교시험 폴더의 발문 작성 기준과 표현집 갱신")
    phrases.add_argument("--find", help="수집한 표현에서 찾을 단어나 구절")
    phrases.add_argument("--course", help="용례를 찾을 과목")
    phrases.add_argument("--form", choices=("선택형", "단답형", "서답형"), help="용례를 찾을 응답 형식")
    for name in (
        "intake",
        "screen",
        "make",
        "create",
        "compose",
        "render",
        "publish",
        "dispatch",
        "receive",
        "feedback",
        "author",
        "adopt",
        "scope",
    ):
        p = sub.add_parser(name)
        p.add_argument("--job", required=True)
        if name in {"intake", "screen", "make"}:
            p.add_argument("--source", type=Path, required=name == "intake")
            p.add_argument("--reading", type=Path, help="원본 해시에 결속한 판독 JSON")
        if name == "screen":
            p.add_argument("--mode", choices=("numeric", "deep", "both", "any"), default="any")
            p.add_argument("--top", type=int)
            p.add_argument("--plans", type=Path, help="원문별 풀이와 비교할 심화 방향을 등록하는 JSON")
        if name == "make":
            sel = p.add_mutually_exclusive_group()
            sel.add_argument("--item", action="append", help="원번호 또는 문항 ID. 유형을 한정할 때는 19:심화변형처럼 지정")
            sel.add_argument("--top", type=int)
            p.add_argument("--numeric", type=int)
            p.add_argument("--deep", type=int)
        if name in {"compose", "render", "publish", "feedback", "dispatch", "receive"}:
            p.add_argument("--build", help="기본값은 최근 제작 판본")
        if name == "receive":
            p.add_argument("--project", required=True, choices=("그림제작소", "해설지작성"))
            p.add_argument("--result", type=Path, help="프로젝트가 반환한 결과 JSON (기본값은 의뢰 폴더의 결과.json)")
        if name in {"compose", "render"}:
            p.add_argument("--note-gap-pt", type=float, default=9.5, help="미주 사이의 간격(포인트)")
        if name == "publish":
            p.add_argument("--review", type=Path, required=True)
        if name == "feedback":
            p.add_argument("--number", type=int, required=True)
            p.add_argument("--text", required=True)
        if name == "author":
            p.add_argument("--item", required=True)
        if name in {"author", "create"}:
            p.add_argument("--manuscript", type=Path, required=True)
        if name == "adopt":
            p.add_argument("--draft", required=True)
            p.add_argument("--review", type=Path, required=True)
        if name == "scope":
            p.add_argument("--course", action="append", default=[])
            p.add_argument("--unit", action="append", default=[])
            p.add_argument("--curriculum-version")
            p.add_argument("--standard", "--achievement-standard", dest="achievement_standards", action="append",
                           help="직접 평가할 성취기준 코드 또는 학교에서 지정한 기준명 (반복 가능)")
            p.add_argument("--through-topic", action="append", help="과목별로 포함할 마지막 소단원 (과목:소단원 또는 CU-ID)")
            p.add_argument("--forbid-concept", action="append", help="이번 시험 범위에서 제외한 개념")
    args = parser.parse_args()
    if args.action == "phrases":
        from .phrasebook import REPORT, SHELF, STANDARDS, course_name, refresh

        book = refresh(args.root)
        s = book.stats
        print(
            f"입력 {s['files']}개 · 고유 시험지 {s['exams']}개 · 문항 {s['questions']}개 · 표현 {len(book.entries)}개"
        )
        print(
            f"신규 판독 {s['parsed']}개 · 캐시 사용 {s['cached']}개 · 중복 {s['duplicates']}개 · 확인할 파일 {len(book.issues)}개"
        )
        if args.find or args.course or args.form:
            course = course_name(args.course or "")
            local = {s for s, c in book.courses.items() if course and c == course}
            response_form = "서답형" if args.form == "단답형" else args.form
            hits = [
                (e, {k: v for k, v in e.sources.items() if not args.course or k in local})
                for e in book.entries
                if (not response_form or e.form == response_form)
                and (not args.find or all(term in e.text for term in args.find.split()))
            ]
            response_form = "서답형" if args.form == "단답형" else args.form
            hits = [(e, sources) for e, sources in hits if sources]
            print(f"일치 {len(hits)}개 항목")
            for e, sources in sorted(hits, key=lambda hit: book.coverage(hit[1]), reverse=True)[:12]:
                schools, exams = book.coverage(sources)
                print(f"  {e.role} · {e.form} · {e.topic} · 학교 {schools}곳 · 시험지 {exams}개  {e.text}  ({next(iter(sources.values()))})")
        print(args.root.resolve() / SHELF / STANDARDS)
        print(args.root.resolve() / SHELF / REPORT)
        return
    job = Job(args.root, args.job)
    try:
        if getattr(args, "reading", None) and not args.source:
            raise ValueError("판독 파일과 대응하는 원본을 지정하세요.")
        if getattr(args, "source", None):
            key, n = job.add_source(args.source, args.reading)
            print(f"원본 {key[:12]} · {n}문항 접수")
        if args.action == "intake":
            return
        if args.action == "scope":
            from .curriculum import bind_scope

            scope = {"courses": args.course, "units": args.unit}
            if any(s.strip().endswith("까지") or not s.strip() for s in args.achievement_standards or []):
                raise ValueError("성취기준을 적으세요. 소단원 진도 상한은 --through-topic으로 지정하세요.")
            for key, value in (("curriculum_version", args.curriculum_version), ("achievement_standards", args.achievement_standards),
                               ("through_topics", args.through_topic),
                               ("forbidden_concepts", args.forbid_concept)):
                if value:
                    scope[key] = value
            scope = bind_scope(scope)
            write_json(job.path / "수업범위.json", scope)
            print(scope)
        elif args.action == "screen":
            if args.top is not None and args.top < 1:
                raise ValueError("추천 수는 양수여야 합니다.")
            modes = {"any": [], "numeric": ["numeric"], "deep": ["deep"], "both": ["numeric", "deep"]}[
                args.mode
            ]
            all_items, selected = screen(job, modes, args.top, plans=args.plans)
            print(f"전체 {len(all_items)}문항 · 추천 {len(selected)}문항")
            for r in selected:
                direction = next((p["title"] for p in r["directions"] if p["priority"]), "")
                print(f"  {r['id']}   {direction if direction and modes != ['numeric'] else r['idea']}")
            print(job.path / "선별표.md")
        elif args.action == "create":
            from .commission import dispatch
            from .creation import create

            folder, manifest = create(job, args.manuscript)
            service, target = dispatch(job, manifest)
            print(f"창작 원고 {len(manifest['variants'])}문항 · {folder}\n{service} 의뢰 접수 경로: {target}")
        elif args.action == "make":
            both = args.numeric is None and args.deep is None
            selectors = args.item
            if args.source and selectors:
                selectors = [v if "/" in v else key[:12] + "/" + v for v in selectors]
            folder, m = make(
                job,
                selectors,
                args.top,
                1 if both else args.numeric or 0,
                1 if both else args.deep or 0,
            )
            print(f"변형 원고 검산 {len(m['variants'])}문항 · 판본 {m['signature']}")
            print(
                f"발문 표현집 · 고유 시험지 {m['phrasebook']['exams']}개 · 표현 {m['phrasebook']['phrases']}개"
                f" · 확인할 파일 {m['phrasebook']['files_to_check']}개"
            )
            for r in m["counts"]:
                print(f"{r['mode']} {r['prepared']}/{r['requested']} {r['reason']}")
            print(folder)
            from .commission import dispatch
            service, target = dispatch(job, m)
            print(f"{service} 의뢰 접수 경로: {target}")
        elif args.action in {"dispatch", "receive"}:
            from .commission import (
                FIGURE,
                dispatch,
                inbox,
                picture_assets,
                receive,
                requests,
                storage,
            )
            _, m = job.latest_build(args.build)
            if args.action == "receive":
                figures, solve, _ = requests(m, picture_assets(job, m)[0] if args.project != FIGURE else [])
                packet = figures if args.project == FIGURE else solve
                path = args.result or (inbox(args.project, packet) / "결과.json")
                receipt = receive(job, m, args.project, path)
                print(f"{args.project} 회신 접수: {receipt}")
                warnings = storage(job, m, args.project) / receipt / "해설진도_확인.json"
                if warnings.exists():
                    print(f"해설의 진도 확인 사항 · {warnings}")
            if args.action == "dispatch" or args.project == FIGURE:
                service, target = dispatch(job, m)
                print(f"{service} 의뢰 접수 경로: {target}")
        elif args.action == "compose":
            from .native import compose

            print(compose(job, args.build, note_gap_pt=args.note_gap_pt))
        elif args.action == "render":
            from .native import render

            folder, p = render(job, args.build, note_gap_pt=args.note_gap_pt)
            print(f"한글 재저장·재열기 완료 · 검수 지면 {len(p['pages'])}쪽\n{folder}")
        elif args.action == "publish":
            from .native import publish

            print(publish(job, args.review, args.build))
        elif args.action == "author":
            item = direct_records(job.items(), [args.item])[0]
            print(editorial.stage(job, item, args.manuscript) / "문제전용.json")
        elif args.action == "adopt":
            print(editorial.accept(job, args.draft, args.review))
        elif args.action == "feedback":
            _, m = job.latest_build(args.build)
            if not 1 <= args.number <= len(m["variants"]) or not args.text.strip():
                raise ValueError("제작 판본 안의 번호와 피드백을 지정하세요.")
            with job.db:
                job.db.execute(
                    "CREATE TABLE IF NOT EXISTS feedback(build TEXT,item TEXT,created TEXT,comment TEXT)"
                )
                job.db.execute(
                    "INSERT INTO feedback VALUES(?,?,?,?)",
                    (
                        m["signature"],
                        m["variants"][args.number - 1]["id"],
                        datetime.now(UTC).isoformat(),
                        args.text,
                    ),
                )
            print(f"{args.number}번 피드백을 해당 판본에 저장했습니다.")
    finally:
        job.db.close()


if __name__ == "__main__":
    try:
        main()
    except (ValueError, OSError, sqlite3.Error) as e:
        print(str(e), file=sys.stderr)
        sys.exit(2)
