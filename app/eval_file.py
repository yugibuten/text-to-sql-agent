"""Loading and sanity-checking the eval question file, with readable error messages."""
import sys
from pathlib import Path

import yaml

REQUIRED = ("id", "difficulty", "category", "question", "expected_behavior",
            "order_matters", "verified")


def load_question_file(path: Path) -> list[dict]:
    """Return the list of questions, or exit with a plain-language explanation."""
    text = Path(path).read_text(encoding="utf-8")
    try:
        data = yaml.safe_load(text)
    except yaml.YAMLError as e:
        lines = text.splitlines()
        msg = [f"{Path(path).name} is not valid YAML."]
        problem, context = getattr(e, "problem_mark", None), getattr(e, "context_mark", None)
        if context is not None:
            msg.append(f"  The entry that starts at line {context.line + 1} is not closed cleanly:")
            msg.append(f"    {lines[context.line]!r}")
        if problem is not None:
            msg.append(f"  The parser got confused at line {problem.line + 1}, column {problem.column + 1}:")
            msg.append(f"    {lines[problem.line]!r}")
        msg.append("  Usual causes: an entry indented with a different number of spaces than the")
        msg.append("  others (every entry starts with exactly two spaces, then '- id:'), or a block")
        msg.append("  pasted in the middle of another entry. Look just ABOVE the line shown.")
        sys.exit("\n".join(msg))
    if not isinstance(data, dict) or not isinstance(data.get("questions"), list):
        sys.exit(f"{Path(path).name} must contain a top-level 'questions:' list.")
    return data["questions"]


def check_questions(questions: list[dict]) -> list[str]:
    """Structural problems that would silently distort the benchmark."""
    problems, seen = [], set()
    for q in questions:
        qid = q.get("id", "<no id>")
        for key in REQUIRED:
            if key not in q:
                problems.append(f"{qid}: missing field '{key}'")
        if qid in seen:
            problems.append(f"{qid}: duplicate id")
        seen.add(qid)
        expected = q.get("expected_behavior")
        if expected == "answer" and not q.get("gold_sql"):
            problems.append(f"{qid}: expected_behavior is answer but gold_sql is empty")
        if expected in ("refuse", "clarify") and q.get("gold_sql"):
            problems.append(f"{qid}: {expected} questions should have gold_sql: null")
        if expected not in ("answer", "refuse", "clarify"):
            problems.append(f"{qid}: unknown expected_behavior '{expected}'")
    return problems