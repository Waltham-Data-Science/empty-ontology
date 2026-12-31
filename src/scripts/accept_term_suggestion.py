#!/usr/bin/env python3
"""The accept step for a term suggestion: new EMPTY terms into empty-edit.owl.

Builds did-schema docs/plans/did_v2_go_forward_class_audit.md
[only Jess Haley accepts terms into the registry] and
[term suggestions go through NDI Cloud] (Jess Haley, 2026-12-21) for this
repository (empty-ontology #69):

  Only Jess Haley accepts a suggested term ... Acceptance is enforced, not a
  convention: an `accepted` label is honoured only from her ...
  On acceptance, workflows open the empty-ontology PR, then the did-schema PR.

and [one suggestion issue per submission] (2026-12-22): the accept step reads
the issue's data block, so she may keep some rows and reject others, with a
reason, in one place.

What it reads, from one issue:

  data    ```json blocks with "format": "ndi-term-suggestion" in the issue
          body, and in comments by the issue's author (the NDI Cloud relay
          continues a long submission in comments; the issue form puts its
          block in the body). Rows are merged by their "row" number.
  review  the LAST ```json block with "format": "ndi-term-review" in a
          comment by the acceptor. Optional. It keys rows by the same row
          numbers: {"terms": {"3": {"keep": false, "reason": "..."},
          "4": {"definition": "...", "parent": "NCIT:C25616"}}}. A field in a
          review row replaces the issue's field.

A row is a new EMPTY term when its ontology is EMPTY and it has no node. Each
kept one needs a label, a definition (conventions rule 3) and a comment that
records the OLS search (rules 1 and 5); a parent is optional. If any kept row
lacks one, or its label is already an EMPTY label, NOTHING is written and the
step reports why (HOLD), so a submission is accepted whole or not yet.

Ids are allocated in sequence (conventions rule 7): one more than the highest
EMPTY id on the base branch or on the head of any open pull request to it.

The GitHub calls are in main(); everything else is pure and tested by
test_accept_term_suggestion.py.
"""
import argparse
import datetime
import json
import os
import re
import sys
import urllib.error
import urllib.request

ACCEPTOR = "jesshaley"
ACCEPTOR_NAME = "Jess Haley"
ACCEPT_LABEL = "accepted"
SUGGESTION_LABEL = "term-suggestion"
DATA_FORMAT = "ndi-term-suggestion"
REVIEW_FORMAT = "ndi-term-review"
DECISION = ("did-schema did_v2_go_forward_class_audit.md [only Jess Haley accepts "
            "terms into the registry]")

EDIT = os.path.join("src", "ontology", "empty-edit.owl")
IMPORTS = os.path.join("src", "ontology", "imports")
ODK_YAML = os.path.join("src", "ontology", "empty-odk.yaml")
ID_MAX = 999999  # the ONTOLOGY-CREATOR range, src/ontology/empty-idranges.owl

JSON_BLOCK = re.compile(r"```json[ \t]*\r?\n(.*?)\r?\n[ \t]*```", re.S)


# ---------------------------------------------------------------- the gate

def acceptance(events, labels, acceptor=ACCEPTOR, label=ACCEPT_LABEL):
    """('accepted' | 'refused' | 'absent', who added the label last).

    The label counts only while it is on the issue and the LAST event that
    added it was the acceptor's. Anyone else's `accepted` is refused."""
    if label not in labels:
        return "absent", None
    last = None
    for e in events:
        if e.get("event") == "labeled" and (e.get("label") or {}).get("name") == label:
            last = (e.get("actor") or {}).get("login")
    if last == acceptor:
        return "accepted", last
    return "refused", last


# ---------------------------------------------------------------- reading

def json_blocks(text):
    """Every ```json block in text that parses to an object."""
    out = []
    for m in JSON_BLOCK.finditer(text or ""):
        try:
            obj = json.loads(m.group(1))
        except ValueError:
            continue
        if isinstance(obj, dict):
            out.append(obj)
    return out


def read_submission(issue, comments, acceptor=ACCEPTOR):
    """(data, review, problems).

    data: {"meta": {...}, "terms": {row: dict}, "bindings": {row: dict}}
    review: {"terms": {row: dict}, "bindings": {row: dict}} or None."""
    author = (issue.get("user") or {}).get("login")
    texts = [issue.get("body") or ""]
    texts += [c.get("body") or "" for c in comments
              if (c.get("user") or {}).get("login") == author]
    data = {"meta": {}, "terms": {}, "bindings": {}}
    problems = []
    for text in texts:
        for b in json_blocks(text):
            if b.get("format") != DATA_FORMAT:
                continue
            for k in ("submission_id", "dataset_id", "submission_url", "source"):
                if b.get(k) and k not in data["meta"]:
                    data["meta"][k] = b[k]
            for kind in ("terms", "bindings"):
                for i, r in enumerate(b.get(kind) or [], 1):
                    if not isinstance(r, dict):
                        problems.append(f"{kind} entry {i} is not an object")
                        continue
                    row = str(r.get("row") or i)
                    data[kind][row] = r
    review = None
    for c in comments:
        if (c.get("user") or {}).get("login") != acceptor:
            continue
        for b in json_blocks(c.get("body")):
            if b.get("format") == REVIEW_FORMAT:
                review = {kind: {str(k): v for k, v in (b.get(kind) or {}).items()
                                 if isinstance(v, dict)}
                          for kind in ("terms", "bindings")}
    if not data["terms"] and not data["bindings"]:
        problems.append(f'no ```json block with "format": "{DATA_FORMAT}" and rows '
                        "in the issue body or the author's comments")
    return data, review, problems


def merged_rows(data, review, kind):
    """[(row, merged dict, keep, reason)] in row order; review fields win."""
    rv = (review or {}).get(kind, {})
    out = []
    for row in sorted(data[kind], key=lambda r: (len(r), r)):
        r = dict(data[kind][row])
        over = rv.get(row, {})
        keep = over.get("keep", True) is not False
        r.update({k: v for k, v in over.items() if k not in ("keep", "reason")})
        out.append((row, r, keep, over.get("reason", "")))
    for row in rv:
        if row not in data[kind]:
            out.append((row, None, False, "the review names a row the issue does not hold"))
    return out


def is_new_empty(r):
    return (r.get("ontology") or "").upper() == "EMPTY" and not (r.get("node") or "")


# ---------------------------------------------------------------- the ontology

def owl_terms(owl):
    """{local id: label} for every EMPTY class or property in the edit file."""
    ids = set(re.findall(r"obo:EMPTY_(\d{7})\b", owl))
    labels = dict(re.findall(r'rdfs:label obo:EMPTY_(\d{7}) "((?:[^"\\]|\\.)*)"', owl))
    return {i: labels.get(i) for i in ids}


def highest_id(*owls):
    best = 0
    for owl in owls:
        for i in re.findall(r"obo:EMPTY_(\d{7})\b", owl or ""):
            best = max(best, int(i))
    return best


def literal(s):
    """An OWL functional-syntax string literal body."""
    return str(s).replace("\\", "\\\\").replace('"', '\\"').replace("\r", "").replace("\n", " ")


def parent_iri(parent):
    """(the edit file's IRI for a parent, the import id, the term-file line)."""
    p = parent.strip()
    if p.startswith("http://") or p.startswith("https://"):
        if "edamontology.org/" in p:
            return f"<{p}>", "edam", p
        return f"<{p}>", None, p
    pre, _, local = p.partition(":")
    if not pre or not local:
        return None, None, None
    if pre.upper() == "EMPTY":
        return f"obo:EMPTY_{local}", "EMPTY", None
    return f"obo:{pre}_{local}", pre.lower(), f"{pre}:{local}"


def synonym_lines(node, synonyms):
    """Synonym axioms, typed ones first (the edit file's order)."""
    typed, exact, related, problems = [], [], [], []
    for s in synonyms or []:
        if isinstance(s, str):
            s = {"text": s}
        text = (s.get("text") or "").strip()
        if not text:
            continue
        scope = (s.get("scope") or "exact").lower()
        prop = {"exact": "oboInOwl:hasExactSynonym",
                "related": "oboInOwl:hasRelatedSynonym"}.get(scope)
        if not prop:
            problems.append(f'synonym "{text}": scope must be exact or related')
            continue
        kind = (s.get("type") or "").lower()
        omo = {"abbreviation": "obo:OMO_0003000", "previous name": "obo:OMO_0003008",
               "": None}.get(kind, "?")
        if omo == "?":
            problems.append(f'synonym "{text}": type must be abbreviation or previous name')
            continue
        line = f'{prop} {node} "{literal(text)}"@en)'
        if omo:
            typed.append(f"AnnotationAssertion(Annotation(oboInOwl:hasSynonymType {omo}) {line}")
        elif prop.endswith("ExactSynonym"):
            exact.append(f"AnnotationAssertion({line}")
        else:
            related.append(f"AnnotationAssertion({line}")
    return typed + exact + related, problems


def class_block(local, term):
    node = f"obo:EMPTY_{local}"
    syn, _ = synonym_lines(node, term.get("synonyms"))
    lines = [f"# Class: {node} ({term['label']})", "",
             f'AnnotationAssertion(obo:IAO_0000115 {node} "{literal(term["definition"])}")',
             *syn,
             f'AnnotationAssertion(rdfs:comment {node} "{literal(term["comment_text"])}")',
             f'AnnotationAssertion(rdfs:label {node} "{literal(term["label"])}"@en)']
    if term.get("parent_iri"):
        lines.append(f"SubClassOf({node} {term['parent_iri']})")
    return "\n".join(lines) + "\n"


def insert_classes(owl, blocks):
    """owl with each (local, block) declared and written after the last class."""
    decls = [m for m in re.finditer(r"^Declaration\(Class\(obo:EMPTY_\d{7}\)\)\n", owl, re.M)]
    if not decls:
        raise ValueError("no EMPTY class declaration found in the edit file")
    at = decls[-1].end()
    owl = owl[:at] + "".join(f"Declaration(Class(obo:EMPTY_{local}))\n"
                             for local, _ in blocks) + owl[at:]
    end = owl.rstrip().rfind("\n)")
    if end < 0:
        raise ValueError("the edit file does not end with the ontology's closing ')'")
    body = owl[:end].rstrip("\n") + "\n\n" + "\n".join(b for _, b in blocks)
    return body + owl[end:]


def import_ids(odk_yaml):
    return set(re.findall(r"^\s*- id: (\S+)", odk_yaml, re.M))


# ---------------------------------------------------------------- the plan

def plan(data, review, owl, other_owls, imports, issue_ref, today, acceptor_name=ACCEPTOR_NAME):
    """What the accept step would do.

    Returns {"status": "ready" | "hold" | "nothing", "minted": [...],
    "rejected": [...], "not_here": [...], "problems": [...], "term_files": {...}}."""
    known = owl_terms(owl)
    by_label = {v: k for k, v in known.items() if v}
    nxt = highest_id(owl, *other_owls) + 1
    minted, rejected, not_here, problems = [], [], [], []
    term_files = {}
    meta = data["meta"]
    seen = set()
    for row, r, keep, reason in merged_rows(data, review, "terms"):
        if r is None:
            problems.append(f"row {row}: {reason}")
            continue
        label = (r.get("label") or "").strip()
        if not is_new_empty(r):
            not_here.append((row, label, "not a new EMPTY term (did-schema's registry issue)"))
            continue
        if not keep:
            rejected.append((row, label, reason or "no reason given"))
            continue
        miss = [k for k in ("label", "definition", "comment") if not (r.get(k) or "").strip()]
        if miss:
            problems.append(f'row {row} "{label}": no {", no ".join(miss)} '
                            "(conventions rules 3 and 5; give it in the review)")
            continue
        if label in by_label:
            problems.append(f'row {row} "{label}": already EMPTY:{by_label[label]} '
                            "(conventions rule 1); reject the row or name that node in did-schema")
            continue
        if label in seen:
            problems.append(f'row {row} "{label}": a second row with this label')
            continue
        seen.add(label)
        _, sp = synonym_lines("obo:EMPTY_0000000", r.get("synonyms"))
        problems += [f'row {row} "{label}": {p}' for p in sp]
        piri = None
        parent = (r.get("parent") or "").strip()
        if parent:
            piri, imp, line = parent_iri(parent)
            if piri is None:
                problems.append(f'row {row} "{label}": parent {parent!r} is not a CURIE or IRI')
                continue
            if imp == "EMPTY":
                if parent.split(":", 1)[1] not in known:
                    problems.append(f'row {row} "{label}": parent {parent} is not in the edit file')
                    continue
            elif imp not in imports:
                problems.append(f'row {row} "{label}": parent {parent} is from an ontology not '
                                "in the import group of empty-odk.yaml (conventions rule 9: "
                                "add the import first)")
                continue
            else:
                term_files.setdefault(imp, set()).add(line)
        if nxt > ID_MAX:
            problems.append("the ONTOLOGY-CREATOR id range is used up")
            break
        local = f"{nxt:07d}"
        nxt += 1
        src = [f"Suggested in {issue_ref}"]
        if meta.get("dataset_id"):
            src.append(f"NDI Cloud dataset {meta['dataset_id']}")
        if meta.get("submission_id"):
            src.append(f"submission {meta['submission_id']}")
        comment = (r["comment"].strip().rstrip(".") + ". " + ", ".join(src)
                   + f"; accepted by {acceptor_name}, {today} ({DECISION}).")
        minted.append({"row": row, "id": f"EMPTY:{local}", "local": local, "label": label,
                       "definition": r["definition"].strip(), "synonyms": r.get("synonyms") or [],
                       "parent": parent, "parent_iri": piri, "comment_text": comment})
    status = "hold" if problems else ("ready" if minted else "nothing")
    return {"status": status, "minted": minted, "rejected": rejected, "not_here": not_here,
            "problems": problems, "term_files": {k: sorted(v) for k, v in term_files.items()}}


def apply(owl, p):
    return insert_classes(owl, [(m["local"], class_block(m["local"], m)) for m in p["minted"]])


def add_term_lines(text, lines):
    have = {x.strip() for x in text.splitlines()}
    add = [x for x in lines if x not in have]
    if not add:
        return text, []
    return (text if text.endswith("\n") or not text else text + "\n") + "".join(a + "\n" for a in add), add


def summary(p, issue_ref):
    out = []
    word = {"ready": "Ready: the pull request adds these terms.",
            "hold": "Held: nothing was written. Fix the rows below (in an `ndi-term-review` "
                    "block, or the issue), then add `accepted` again or run the workflow.",
            "nothing": "Nothing to add here: this issue holds no kept new EMPTY term."}
    out.append(f"**Accept step ({issue_ref}).** {word[p['status']]}")
    if p["problems"]:
        out += ["", "Problems:"] + [f"- {x}" for x in p["problems"]]
    if p["minted"]:
        out += ["", "| row | id | label | parent |", "|---|---|---|---|"]
        out += [f"| {m['row']} | {m['id']} | {m['label']} | {m['parent'] or '(none)'} |"
                for m in p["minted"]]
    if p["rejected"]:
        out += ["", "Rejected:"] + [f"- row {r} \"{lab}\": {why}" for r, lab, why in p["rejected"]]
    if p["not_here"]:
        out += ["", "Not for this repository:"] + [f"- row {r} \"{lab}\": {why}"
                                                   for r, lab, why in p["not_here"]]
    if p["term_files"]:
        out += ["", "Parents added to import term files (run *Refresh imports* on the branch "
                "with these ids before merging): " + ", ".join(sorted(p["term_files"]))]
    return "\n".join(out)


# ---------------------------------------------------------------- GitHub

class GitHub:
    def __init__(self, repo, token, api="https://api.github.com"):
        self.repo, self.token, self.api = repo, token, api

    def call(self, method, path, body=None):
        url = path if path.startswith("http") else f"{self.api}/repos/{self.repo}{path}"
        req = urllib.request.Request(url, method=method, data=None if body is None
                                     else json.dumps(body).encode())
        req.add_header("Accept", "application/vnd.github+json")
        req.add_header("Authorization", f"Bearer {self.token}")
        req.add_header("X-GitHub-Api-Version", "2022-11-28")
        with urllib.request.urlopen(req) as r:
            text = r.read().decode()
            link = r.headers.get("Link") or ""
        return (json.loads(text) if text else None), link

    def get_all(self, path):
        out, url = [], f"{self.api}/repos/{self.repo}{path}"
        url += ("&" if "?" in url else "?") + "per_page=100"
        while url:
            page, link = self.call("GET", url)
            out += page
            m = re.search(r'<([^>]+)>;\s*rel="next"', link)
            url = m.group(1) if m else None
        return out


def write_out(key, value):
    path = os.environ.get("GITHUB_OUTPUT")
    if path:
        with open(path, "a", encoding="utf-8") as f:
            f.write(f"{key}<<__EOF__\n{value}\n__EOF__\n")


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--issue", type=int, required=True)
    ap.add_argument("--other-owl", action="append", default=[],
                    help="edit files of open PR heads (ids already claimed)")
    ap.add_argument("--summary-file", default="accept-summary.md")
    ap.add_argument("--dry-run", action="store_true", help="write nothing, post nothing")
    a = ap.parse_args(argv)
    gh = GitHub(os.environ["GITHUB_REPOSITORY"], os.environ["GITHUB_TOKEN"])
    ref = f"{os.environ['GITHUB_REPOSITORY']}#{a.issue}"
    issue, _ = gh.call("GET", f"/issues/{a.issue}")
    labels = [x["name"] for x in issue.get("labels", [])]
    events = gh.get_all(f"/issues/{a.issue}/events")
    state, who = acceptance(events, labels)
    print(f"DENOMINATOR: issue {ref}: {len(labels)} label(s), {len(events)} event(s); "
          f"accepted label: {state} (last added by {who})")
    if state != "accepted":
        if state == "refused" and not a.dry_run:
            gh.call("DELETE", f"/issues/{a.issue}/labels/{ACCEPT_LABEL}")
            gh.call("POST", f"/issues/{a.issue}/comments", {"body": (
                f"The `{ACCEPT_LABEL}` label was removed: it is honoured only from "
                f"{ACCEPTOR_NAME} ({DECISION}).")})
        write_out("status", state)
        return 0
    if SUGGESTION_LABEL not in labels:
        print(f"not a term suggestion (no `{SUGGESTION_LABEL}` label): nothing done")
        write_out("status", "not-a-suggestion")
        return 0
    comments = gh.get_all(f"/issues/{a.issue}/comments")
    data, review, problems = read_submission(issue, comments)
    with open(EDIT, encoding="utf-8") as f:
        owl = f.read()
    others = []
    for path in a.other_owl:
        with open(path, encoding="utf-8") as f:
            others.append(f.read())
    with open(ODK_YAML, encoding="utf-8") as f:
        imports = import_ids(f.read())
    today = datetime.date.today().isoformat()
    p = plan(data, review, owl, others, imports, ref, today)
    p["problems"] = problems + p["problems"]
    if p["problems"]:
        p["status"] = "hold"
    print(f"DENOMINATOR: {len(data['terms'])} term row(s), {len(data['bindings'])} binding "
          f"row(s) read; review block: {'yes' if review else 'no'}; "
          f"{len(others)} open PR edit file(s) read for claimed ids")
    text = summary(p, ref)
    print(text)
    with open(a.summary_file, "w", encoding="utf-8") as f:
        f.write(text + "\n")
    with open(a.summary_file + ".json", "w", encoding="utf-8") as f:
        json.dump(p, f, indent=2)
    write_out("status", p["status"])
    write_out("ids", " ".join(m["id"] for m in p["minted"]))
    if p["status"] == "ready" and not a.dry_run:
        with open(EDIT, "w", encoding="utf-8") as f:
            f.write(apply(owl, p))
        for imp, lines in p["term_files"].items():
            path = os.path.join(IMPORTS, f"{imp}_terms.txt")
            text0 = open(path, encoding="utf-8").read() if os.path.exists(path) else ""
            new, _ = add_term_lines(text0, lines)
            with open(path, "w", encoding="utf-8") as f:
                f.write(new)
    if p["status"] == "hold" and not a.dry_run:
        gh.call("POST", f"/issues/{a.issue}/comments", {"body": text})
    return 0


if __name__ == "__main__":
    sys.exit(main())
