"""Regression cases for the standalone Markdown citation verifier."""
import unittest

from verify_cited_answers import report


SOURCE = "https://docs.example.org/archive"
OTHER = "https://docs.example.org/other"


def rubric(source=SOURCE, patterns=None):
    alt = {"source": source, "all": ["manager", "approves"] if patterns is None else patterns}
    return {"id": "q", "question": "Who approves?", "maxExtraSources": 0,
            "requirements": [{"description": "Manager approves", "alternatives": [alt]}]}


def evaluate(answer, case=None, guards=(), exit_code=0):
    row = {"id": "q", "answer": answer, "exitCode": exit_code}
    return report([case or rubric()], [row], guards)["cases"]["q"]


class CitationTests(unittest.TestCase):
    def test_visible_citation_formats(self):
        for answer in (f"Manager approves. ({SOURCE})", f"Manager approves. <{SOURCE}>",
                       f"Manager approves. {SOURCE}/.", f"Manager approves. [Guide]({SOURCE})",
                       f"[Manager approves]({SOURCE})", f'Manager [approves]({SOURCE} "guide")',
                       f"## Manager\n\n| Approves | [Guide]({SOURCE}) |"):
            with self.subTest(answer=answer):
                self.assertTrue(evaluate(answer)["complete"])

    def test_url_with_parentheses_is_not_truncated(self):
        source = SOURCE + "_(New)"
        answer = f"Manager approves. [Guide]({source})."
        self.assertTrue(evaluate(answer, rubric(source))["complete"])
        self.assertFalse(evaluate(answer, rubric(SOURCE + "_(New"))["complete"])

    def test_hidden_and_detached_evidence_cannot_pass(self):
        for answer in (f"<!-- Manager approves.\n[Guide]({SOURCE}) -->",
                       f"Manager approves. <!-- [Guide]({SOURCE}) -->",
                       f"Manager approves. ![Guide]({SOURCE})", f"Manager approves.\n\n[Guide]({SOURCE})",
                       f"- Manager approves.\n- [Guide]({SOURCE})", f"Manager approves. [Guide]({OTHER})"):
            with self.subTest(answer=answer):
                self.assertFalse(evaluate(answer)["complete"])

    def test_adjacent_links_support_the_same_claim_without_lending_their_labels(self):
        case = rubric()
        case["maxExtraSources"] = 1
        self.assertTrue(evaluate(f"Manager approves. [A]({OTHER}) [B]({SOURCE})", case)["complete"])
        self.assertFalse(evaluate(f"[Manager approves]({OTHER}) [Guide]({SOURCE})", case)["complete"])
        self.assertFalse(evaluate(f"Manager approves. [A]({OTHER}) Staff files. [B]({SOURCE})", case)["complete"])

    def test_hidden_comments_add_neither_contradictions_nor_extra_sources(self):
        guards = [{"id": "wrong", "subject": "manager", "bad": "refuses"}]
        answer = f"Manager approves. [Guide]({SOURCE})"
        denial = f"Manager refuses. [Guide]({OTHER})"
        self.assertTrue(evaluate(answer + f" <!-- {denial} -->", guards=guards)["complete"])
        result = evaluate(answer + " " + denial, guards=guards)
        self.assertEqual(result["extraSources"], [OTHER])
        self.assertEqual(result["violations"], ["wrong"])
        self.assertFalse(result["complete"])

    def test_malformed_rubrics_and_invalid_runs_do_not_pass(self):
        for patterns in ("manager", [], [""], [" "], [1]):
            with self.subTest(patterns=patterns), self.assertRaises(ValueError):
                evaluate("Manager approves.", rubric(None, patterns))
        with self.assertRaises(ValueError):
            evaluate("Manager approves.", rubric(None), exit_code=False)
        self.assertFalse(evaluate("Manager approves.", rubric(None), exit_code=1)["complete"])
        self.assertTrue(evaluate("Manager approves.", rubric(None))["complete"])


if __name__ == "__main__":
    unittest.main()
