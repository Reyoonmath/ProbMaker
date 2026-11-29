"""Synthetic integration checks. All requests and replies live in a temporary folder."""

import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from examples.make_demo import write_demo
from probmaker.commission import SOLVE, approved, dispatch, receive
from probmaker.curriculum import bind_scope
from probmaker.files import read_json, write_json
from probmaker.intake import recognize
from probmaker.maths import plan_variant, publication_text, solution
from probmaker.paper_checks import note_bindings
from probmaker.standalone_paper import document, inspect_package
from probmaker.workflow import Job, make


class ExchangeTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        outline = Path(__file__).resolve().parents[1] / "examples" / "outline.json"
        self.outline = self.root / "outline.json"
        self.outline.write_bytes(outline.read_bytes())
        self.enterContext(patch.dict("os.environ", {"PROBMAKER_OUTLINE": str(self.outline),
                                                   "PROBMAKER_EXCHANGE": str(self.root / "exchange")}))

    def test_pinned_outline(self):
        scope = bind_scope({"courses": ["공통수학1"], "through_topics": ["demo-root-location"]})
        self.outline.write_bytes(self.outline.read_bytes() + b"\n")
        with self.assertRaisesRegex(ValueError, "판본"):
            bind_scope(scope)

    def test_translated_composition_and_boxed_conditions(self):
        source = {"family": "composition", "axis": 11, "shift": -4}
        numeric, _, _ = plan_variant(source, "숫자변형", 1)
        self.assertNotEqual(solution(source)[0], solution(numeric)[0])
        deep, _, _ = plan_variant(source, "심화변형", 1)
        prompt = publication_text(deep)
        self.assertEqual([s[:3] for s in prompt.splitlines()[1:3]], ["(가)", "(나)"])
        self.assertEqual(recognize(prompt), deep)

    def test_numeric_reader_and_editable_endnote(self):
        source = self.root / "new.pdf"
        write_demo(source)
        job = Job(self.root, "test")
        self.addCleanup(job.db.close)
        job.add_source(source)
        _, build = make(job, ["1"], None, 1, 0)
        project, folder = dispatch(job, build)
        self.assertEqual(project, SOLVE)
        self.assertFalse((folder / "원문비교.json").exists())
        packet = read_json(folder / "의뢰.json")
        question, = packet["items"]
        self.assertNotIn("answer", question)
        self.assertIn("x^2-24x+k=0", question["prompt"])
        ids = {key: question[key] for key in ("id", "question_sha256")}
        header = {"project": SOLVE, "request_sha256": packet["request_sha256"], "reviewer": "test-reader"}
        first = {**header, "items": [], "numeric_items": [{
            **ids, "answer": "15", "shortest_solution": "두 근은 12에서 같은 거리이고 그 거리의 제곱은 1부터 15까지이다."
        }]}
        write_json(folder / "최초풀이.json", first)
        dispatch(job, build)
        self.assertTrue((folder / "원문비교.json").is_file())
        reply = {**header, **read_json(folder / "최초풀이_접수.json"), "writer": "test-writer", "items": [{
            **ids, "answer": "14", "solution": ["$0<144-k<16$이므로 정수 $k$는 $15$개이다."],
            "assessment": {"course": question["course"], "unit": question["unit"], "in_scope": True,
                           "concepts": ["이차방정식의 실근의 위치"], "scope_reason": "두 근과 구간의 끝점을 비교했다.",
                           "learning_point": "대칭축에서 가까운 끝점이 허용 거리를 정한다."},
        }]}
        result = folder / "결과.json"
        write_json(result, reply)
        with self.assertRaisesRegex(ValueError, "정답"):
            receive(job, build, SOLVE, result)
        reply["items"][0]["answer"] = "15"
        write_json(result, reply)
        receive(job, build, SOLVE, result)
        assets, notes, _ = approved(job, build)
        output = self.root / "test.hwpx"
        document(output, build["variants"], build["sources"], assets, notes)
        self.assertEqual([note["number"] for note in note_bindings(output)], [1])
        self.assertIn("15", inspect_package(output)["equations"])


if __name__ == "__main__":
    unittest.main()
