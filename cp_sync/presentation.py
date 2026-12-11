import re

from .model import ProblemStatement, language, number

JUDGE_LABELS = {
    "leetcode": "LeetCode", "codeforces": "Codeforces", "atcoder": "AtCoder", "hackerrank": "HackerRank",
    "dmoj": "DMOJ", "vnoj": "VNOJ", "cses": "CSES", "aizu": "Aizu",
    "library-checker": "Library Checker", "yukicoder": "yukicoder", "kattis": "Kattis",
    "timus": "Timus", "spoj": "SPOJ", "codechef": "CodeChef", "kilonova": "Kilonova",
}
METRIC_UNITS = {
    "kattis": ("s", ""),
    "leetcode": ("ms", "MB"), "codeforces": ("ms", "bytes"), "atcoder": ("ms", ""),
    "aizu": ("ms", "KB"), "library-checker": ("s", "bytes"),
    "dmoj": ("ms", "MB"), "vnoj": ("ms", "MB"), "spoj": ("s", ""), "timus": ("ms", "KB"),
    "codechef": ("ms", "MB"), "kilonova": ("s", "KB"),
}

COMMENT_PREFIXES = {
    **dict.fromkeys(("cpp", "c", "cs", "java", "js", "ts", "kt", "rs", "go", "swift", "scala", "dart", "d"), "//"),
    **dict.fromkeys(("py", "rb", "pl", "sh", "ex", "nim", "cr"), "#"),
    **dict.fromkeys(("hs", "lua", "sql"), "--"),
    **dict.fromkeys(("lisp", "rkt"), ";"),
    "erl": "%", "prolog": "%",
}


def one_line(text):
    return " ".join(str(text).split())


def submission_summary(item):
    units = METRIC_UNITS.get(item.judge, ("", ""))
    metrics = []
    for label, raw, percentile, unit in (
        ("Runtime", item.runtime, item.runtime_percentile, units[0]),
        ("Memory", item.memory, item.memory_percentile, units[1]),
    ):
        value = number(raw)
        if value is None:
            continue
        if item.judge == "timus" and label == "Runtime":
            value *= 1000
        if item.judge in ("dmoj", "vnoj"):
            value = value * 1000 if label == "Runtime" else value / 1024
            digits = 0 if label == "Runtime" and value >= 1 else 2
            amount = f"{value:.{digits}f}"
            if digits:
                amount = amount.rstrip("0").rstrip(".")
        else:
            amount = f"{value:g}"
        amount += f" {unit}" if unit else ""
        pct = number(percentile)
        if pct is not None and pct <= 100:
            amount += f" ({pct:.2f}%)"
        metrics.append(f"{label} {amount}")
    problem_id = item.problem_id
    if item.judge == "leetcode" and item.problem_index:
        problem_id = item.problem_index.lstrip("0") or item.problem_index
    elif item.judge == "codeforces" and item.contest_id and item.problem_index:
        problem_id = item.contest_id + item.problem_index
    elif item.judge == "atcoder" and item.contest_id:
        index = item.problem_index
        if not index:
            contest = item.contest_id.lower().replace("-", "_")
            prefix, _, suffix = problem_id.lower().replace("-", "_").rpartition("_")
            if prefix == contest and re.fullmatch(r"[a-z][0-9]*", suffix):
                index = suffix
        if index:
            problem_id = f"{item.contest_id.upper()} {index.upper()}"
    title = one_line(item.problem_name)
    problem = f"{one_line(problem_id)}. {title}" if problem_id else title
    parts = [f"[{JUDGE_LABELS.get(item.judge, item.judge)}] {problem}"]
    if item.verdict != "accepted":
        parts.append(item.verdict.replace("_", " ").title())
    if metrics:
        parts.append(", ".join(metrics))
    return " - ".join(parts)


def render_statement(item, statement):
    if isinstance(statement, str):
        statement = ProblemStatement(statement)
    body = statement.body.strip()
    if not body:
        return None
    lines = [f"# {one_line(item.problem_name)}", "", f"[Original problem]({item.problem_url})"]
    metadata = {key: value for key, value in (item.problem_metadata | statement.metadata).items() if value}
    if metadata:
        lines.extend(["", *(f"- **{key}:** {one_line(value)}" for key, value in metadata.items())])
    return "\n".join([*lines, "", body, ""])


def solution_text(item, with_header):
    code = item.code.rstrip("\n") + "\n"
    name, ext = language(item.language)
    prefix = COMMENT_PREFIXES.get(name, COMMENT_PREFIXES.get(ext))
    if not with_header or not prefix:
        return code

    data = [
        ("Problem", item.problem_name), ("Problem URL", item.problem_url),
        ("Submission ID", item.submission_id), ("Submission", item.url), ("Verdict", item.verdict),
        ("Language", item.language), ("Runtime", item.runtime), ("Memory", item.memory),
        ("Submitted at", item.submitted_at.isoformat()),
    ]
    comment = "".join(f"{prefix} {key}: {one_line(value) if value is not None else 'unavailable'}\n"
                      for key, value in data)
    bom = "\ufeff" if code.startswith("\ufeff") else ""
    lines = code.removeprefix(bom).splitlines(keepends=True)
    start = 1 if lines[0].startswith(("#!", "#lang ")) else 0
    if prefix == "#":
        for i, line in enumerate(lines[:2]):
            if re.match(r"^[ \t\f]*#.*?coding[:=][ \t]*[-\w.]+", line):
                start = max(start, i + 1)
    return bom + "".join(lines[:start]) + comment + "".join(lines[start:])
