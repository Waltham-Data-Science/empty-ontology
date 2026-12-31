"""Tests for accept_term_suggestion.py (empty-ontology #69).

Run from the repository root: python3 -m unittest discover -s src/scripts -v
"""
import json
import os
import re
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(HERE))
sys.path.insert(0, HERE)
import accept_term_suggestion as a  # noqa: E402

with open(os.path.join(ROOT, a.EDIT), encoding="utf-8") as f:
    OWL = f.read()
with open(os.path.join(ROOT, a.ODK_YAML), encoding="utf-8") as f:
    IMPORTS = a.import_ids(f.read())


def block(obj):
    return "```json\n" + json.dumps(obj, indent=2) + "\n```"


def relay_issue(terms, author="ndi-cloud[bot]"):
    """An issue shaped as the NDI Cloud relay files it (ndi-cloud-node
    term-suggestion.filing.ts, format ndi-term-suggestion version 2)."""
    body = "\n".join([
        "<!-- ndi-term-suggestion v2 submission:abc kind:empty-ontology -->",
        "## New EMPTY terms suggested through NDI Cloud", "",
        "| # | label | ontology | node |", "|---|---|---|---|", "",
        "### Machine-readable", "",
        block({"format": "ndi-term-suggestion", "version": 2,
               "policy": "github/term-suggestion@2", "submission_id": "abc",
               "dataset_id": "0123456789abcdef01234567",
               "submission_url": "https://api.ndi-cloud.com/v1/datasets/x/term-suggestions/abc",
               "part": 1, "parts": 1, "terms": terms, "bindings": []}),
    ])
    return {"user": {"login": author}, "body": body}


def review(terms, who="jesshaley"):
    return {"user": {"login": who},
            "body": "Review:\n\n" + block({"format": "ndi-term-review", "version": 1,
                                           "terms": terms})}


NEW = {"row": 2, "label": "widget arena", "ontology": "EMPTY", "node": "", "unsupported": False}
FULL = {"definition": "An enclosure in which an animal is placed to be observed.",
        "comment": "No ontology term found (OLS4, 2026-12-31; queries widget arena)",
        "parent": "NCIT:C25616"}


def labeled(login, name="accepted"):
    return {"event": "labeled", "label": {"name": name}, "actor": {"login": login}}


class TestGate(unittest.TestCase):
    def test_only_the_acceptor_counts(self):
        self.assertEqual(a.acceptance([labeled("jesshaley")], ["accepted"])[0], "accepted")
        self.assertEqual(a.acceptance([labeled("someone")], ["accepted"]), ("refused", "someone"))

    def test_the_last_adder_counts(self):
        ev = [labeled("jesshaley"), {"event": "unlabeled", "label": {"name": "accepted"},
                                     "actor": {"login": "x"}}, labeled("someone")]
        self.assertEqual(a.acceptance(ev, ["accepted"])[0], "refused")
        self.assertEqual(a.acceptance(ev + [labeled("jesshaley")], ["accepted"])[0], "accepted")

    def test_a_removed_label_is_absent(self):
        self.assertEqual(a.acceptance([labeled("jesshaley")], ["term-suggestion"])[0], "absent")

    def test_other_labels_do_not_count(self):
        self.assertEqual(a.acceptance([labeled("jesshaley", "V2")], ["accepted"])[0], "refused")


class TestRead(unittest.TestCase):
    def test_relay_block_and_review(self):
        data, rv, problems = a.read_submission(relay_issue([NEW]), [review({"2": FULL})])
        self.assertEqual(problems, [])
        self.assertEqual(list(data["terms"]), ["2"])
        self.assertEqual(data["meta"]["dataset_id"], "0123456789abcdef01234567")
        self.assertEqual(rv["terms"]["2"]["parent"], "NCIT:C25616")

    def test_a_review_by_anyone_else_is_ignored(self):
        _, rv, _ = a.read_submission(relay_issue([NEW]), [review({"2": FULL}, who="someone")])
        self.assertIsNone(rv)

    def test_continuations_only_from_the_author(self):
        more = {"user": {"login": "ndi-cloud[bot]"}, "body": "Continued.\n\n" + block(
            {"format": "ndi-term-suggestion", "terms": [dict(NEW, row=3, label="b")]})}
        forged = {"user": {"login": "someone"}, "body": block(
            {"format": "ndi-term-suggestion", "terms": [dict(NEW, row=4, label="c")]})}
        data, _, _ = a.read_submission(relay_issue([NEW]), [more, forged])
        self.assertEqual(sorted(data["terms"]), ["2", "3"])

    def test_no_block_is_a_problem(self):
        _, _, problems = a.read_submission({"user": {"login": "x"}, "body": "hi"}, [])
        self.assertTrue(problems)


class TestPlan(unittest.TestCase):
    def run_plan(self, rows, rv, other=()):
        data, r, _ = a.read_submission(relay_issue(rows), [review(rv)] if rv is not None else [])
        return a.plan(data, r, OWL, list(other), IMPORTS, "o/r#1", "2026-12-31")

    def test_relay_row_alone_is_held(self):
        # the relay discloses no definition: the review must give it
        p = self.run_plan([NEW], None)
        self.assertEqual(p["status"], "hold")
        self.assertIn("no definition", p["problems"][0])

    def test_reviewed_row_is_minted_with_the_next_id(self):
        p = self.run_plan([NEW], {"2": FULL})
        self.assertEqual(p["status"], "ready", p["problems"])
        top = a.highest_id(OWL)
        self.assertEqual(p["minted"][0]["id"], f"EMPTY:{top + 1:07d}")
        self.assertEqual(p["term_files"], {"ncit": ["NCIT:C25616"]})

    def test_ids_claimed_by_open_prs_are_skipped(self):
        top = a.highest_id(OWL)
        other = f"Declaration(Class(obo:EMPTY_{top + 5:07d}))"
        p = self.run_plan([NEW], {"2": FULL}, [other])
        self.assertEqual(p["minted"][0]["id"], f"EMPTY:{top + 6:07d}")

    def test_rejected_row_with_reason(self):
        p = self.run_plan([NEW], {"2": {"keep": False, "reason": "use NCIT:C1"}})
        self.assertEqual(p["status"], "nothing")
        self.assertEqual(p["rejected"], [("2", "widget arena", "use NCIT:C1")])

    def test_some_kept_some_rejected(self):
        rows = [NEW, dict(NEW, row=3, label="widget lid")]
        p = self.run_plan(rows, {"2": FULL, "3": {"keep": False, "reason": "not needed"}})
        self.assertEqual(p["status"], "ready")
        self.assertEqual([m["row"] for m in p["minted"]], ["2"])
        self.assertEqual(len(p["rejected"]), 1)

    def test_an_existing_label_is_held(self):
        p = self.run_plan([dict(NEW, label="recording epoch")], {"2": FULL})
        self.assertEqual(p["status"], "hold")
        self.assertIn("EMPTY:0000383", p["problems"][0])

    def test_non_empty_rows_are_not_for_this_repository(self):
        p = self.run_plan([dict(NEW, ontology="UBERON", node="UBERON:0000955")], None)
        self.assertEqual(p["status"], "nothing")
        self.assertEqual(len(p["not_here"]), 1)

    def test_a_parent_outside_the_import_group_is_held(self):
        p = self.run_plan([NEW], {"2": dict(FULL, parent="ZZZ:1")})
        self.assertEqual(p["status"], "hold")
        self.assertIn("import group", p["problems"][0])

    def test_an_unknown_empty_parent_is_held(self):
        p = self.run_plan([NEW], {"2": dict(FULL, parent="EMPTY:9999999")})
        self.assertEqual(p["status"], "hold")

    def test_review_naming_a_missing_row_is_held(self):
        p = self.run_plan([NEW], {"2": FULL, "9": FULL})
        self.assertEqual(p["status"], "hold")


class TestForm(unittest.TestCase):
    def test_the_issue_form_block_is_read(self):
        import yaml  # the workflow installs it
        with open(os.path.join(ROOT, ".github", "ISSUE_TEMPLATE", "term-suggestion.yml")) as f:
            form = yaml.safe_load(f)
        self.assertEqual(form["labels"], [a.SUGGESTION_LABEL])
        self.assertEqual(form["assignees"], [a.ACCEPTOR])
        field = next(x for x in form["body"] if x.get("id") == "data")
        self.assertEqual(field["attributes"]["render"], "json")
        # GitHub renders a `render: json` field as a ```json block under its heading
        body = "### Machine-readable block\n\n```json\n" + field["attributes"]["value"] + "\n```\n"
        filled = body.replace('"label": ""', '"label": "widget arena"').replace(
            '"definition": ""', '"definition": "An enclosure."').replace(
            '"comment": ""', '"comment": "No ontology term found (OLS4)"')
        data, _, problems = a.read_submission({"user": {"login": "x"}, "body": filled}, [])
        self.assertEqual(problems, [])
        p = a.plan(data, None, OWL, [], IMPORTS, "o/r#1", "2026-12-31")
        self.assertEqual(p["status"], "ready", p["problems"])
        # the blank form is held, not minted
        data, _, _ = a.read_submission({"user": {"login": "x"}, "body": body}, [])
        self.assertEqual(a.plan(data, None, OWL, [], IMPORTS, "o/r#1", "d")["status"], "hold")


class TestWrite(unittest.TestCase):
    def test_written_class_follows_the_edit_file(self):
        data, r, _ = a.read_submission(relay_issue([NEW]), [review({"2": dict(
            FULL, definition='A "quoted" enclosure.',
            synonyms=[{"text": "WA", "type": "abbreviation"},
                      {"text": "arena", "scope": "related"}])})])
        p = a.plan(data, r, OWL, [], IMPORTS, "o/r#1", "2026-12-31")
        self.assertEqual(p["status"], "ready", p["problems"])
        out = a.apply(OWL, p)
        local = p["minted"][0]["local"]
        node = f"obo:EMPTY_{local}"
        self.assertIn(f"Declaration(Class({node}))\n", out)
        self.assertTrue(out.rstrip().endswith(")"))
        blk = out[out.index(f"# Class: {node} "):].splitlines()
        self.assertEqual(blk[2], f'AnnotationAssertion(obo:IAO_0000115 {node} '
                                 '"A \\"quoted\\" enclosure.")')
        self.assertTrue(blk[3].startswith("AnnotationAssertion(Annotation(oboInOwl:hasSynonymType "
                                          "obo:OMO_0003000) oboInOwl:hasExactSynonym"))
        self.assertIn("hasRelatedSynonym", blk[4])
        self.assertIn("accepted by Jess Haley, 2026-12-31", blk[5])
        self.assertEqual(blk[6], f'AnnotationAssertion(rdfs:label {node} "widget arena"@en)')
        self.assertEqual(blk[7], f"SubClassOf({node} obo:NCIT_C25616)")
        # the new term reads back the way did-schema's R7 check reads labels
        labels = dict(re.findall(r'rdfs:label obo:EMPTY_(\d+) "([^"]*)"@en', out))
        self.assertEqual(labels[local], "widget arena")
        # every literal still closes: no quote opened and left open on a line
        for line in out.splitlines():
            self.assertEqual(len(re.findall(r'(?<!\\)"', line)) % 2, 0, line)
        # nothing else changed: the declaration, a blank line and the 8-line block
        self.assertEqual(blk[-2:], ["", ")"])
        self.assertEqual(len(out.splitlines()) - len(OWL.splitlines()), 1 + 1 + 8)
        removed = out.replace(f"Declaration(Class({node}))\n", "", 1)
        removed = removed.replace("\n" + "\n".join(blk[:8]) + "\n", "", 1)
        self.assertEqual(removed, OWL)

    def test_term_file_lines_added_once(self):
        text, added = a.add_term_lines("NCIT:C1\n", ["NCIT:C1", "NCIT:C2"])
        self.assertEqual((text, added), ("NCIT:C1\nNCIT:C2\n", ["NCIT:C2"]))


if __name__ == "__main__":
    unittest.main()
