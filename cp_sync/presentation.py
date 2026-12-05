import re

from .model import ProblemStatement, language

COMMENT_PREFIXES = {
    **dict.fromkeys(("cpp", "c", "cs", "java", "js", "ts", "kt", "rs", "go", "swift", "scala", "dart", "d"), "//"),
    **dict.fromkeys(("py", "rb", "pl", "sh", "ex", "nim", "cr"), "#"),
    **dict.fromkeys(("hs", "lua", "sql"), "--"),
    **dict.fromkeys(("lisp", "rkt"), ";"),
    "erl": "%",
}


def one_line(text):
    return " ".join(str(text).split())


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
    prefix = COMMENT_PREFIXES.get(language(item.language)[1])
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
