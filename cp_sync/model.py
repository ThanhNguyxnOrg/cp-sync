import re
import unicodedata
from dataclasses import dataclass, field
from datetime import UTC, datetime
from urllib.parse import quote


class SyncError(Exception):
    pass


class JudgeSyncError(SyncError):
    pass


def timestamp(value, *, default_timezone=UTC):
    if isinstance(value, (int, float)) or str(value).isdigit():
        result = datetime.fromtimestamp(float(value), UTC)
    else:
        result = datetime.fromisoformat(str(value))
        result = result.replace(tzinfo=result.tzinfo or default_timezone).astimezone(UTC)
    if result.timestamp() <= 0:
        raise ValueError("submission timestamp must be positive")
    return result


def slug(value):
    text = unicodedata.normalize("NFKD", str(value)).encode("ascii", "ignore").decode()
    return re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")[:100] or "unknown"


def urlpart(value):
    return quote(str(value), safe="")


VERDICT_ALIASES = {
    "ac": "accepted", "ok": "accepted", "full_ac": "accepted",
    "wa": "wrong_answer", "wrong": "wrong_answer",
    "ce": "compilation_error", "compile_error": "compilation_error",
    "compilation_failed": "compilation_error", "ie": "internal_error",
    "tle": "time_limit_exceeded", "tl": "time_limit_exceeded", "time_limit": "time_limit_exceeded",
    "mle": "memory_limit_exceeded", "ml": "memory_limit_exceeded", "memory_limit": "memory_limit_exceeded",
    "ole": "output_limit_exceeded", "ol": "output_limit_exceeded", "output_limit": "output_limit_exceeded",
    "re": "runtime_error", "rte": "runtime_error",
    "pe": "presentation_error", "ps": "partial", "pc": "partial", "partial_score": "partial",
}
PENDING_VERDICTS = {
    "", "none", "pending", "testing", "running", "judging", "queued", "waiting", "in_queue",
    "in_progress", "wj", "wr", "w", "judging_in_progress", "in_judging", "received",
}


def normalize_verdict(value):
    key = re.sub(r"[^a-z0-9]+", "_", str(value or "").casefold()).strip("_")
    if key in PENDING_VERDICTS or key.startswith(("judging_", "running_", "testing_")):
        return ""
    return VERDICT_ALIASES.get(key, key)


LANGUAGES = (
    ("cpp", "cpp", r"c\+\+|cpp|g\+\+|clang\+\+"),
    ("csharp", "cs", r"c#|csharp|mono"),
    ("python", "py", r"python|pypy|^pyth\b|^py[23]?$|^pandas\b"),
    ("javascript", "js", r"javascript|^node(?:\.?js)?\b|^js(?:\d+)?$"),
    ("typescript", "ts", r"typescript"),
    ("kotlin", "kt", r"kotlin|^kt$"),
    ("java", "java", r"java|^jdk"),
    ("rust", "rs", r"rust"),
    ("go", "go", r"golang|^go(?:\b|\d)"),
    ("ruby", "rb", r"ruby|^rb$"),
    ("swift", "swift", r"swift"),
    ("php", "php", r"php"),
    ("pascal", "pas", r"pascal|delphi|^fpc"),
    ("scala", "scala", r"scala"),
    ("haskell", "hs", r"haskell|^ghc"),
    ("ocaml", "ml", r"ocaml"),
    ("d", "d", r"^d\b|^ldc\d*\b"),
    ("nim", "nim", r"^nim\b"),
    ("lisp", "lisp", r"\blisp\b|^commonlisp\b|^sbcl\b"),
    ("crystal", "cr", r"crystal"),
    ("perl", "pl", r"perl"),
    ("lua", "lua", r"lua"),
    ("dart", "dart", r"dart"),
    ("elixir", "ex", r"elixir"),
    ("erlang", "erl", r"erlang"),
    ("racket", "rkt", r"racket"),
    ("shell", "sh", r"bash|shell|^sh$"),
    ("sql", "sql", r"sql|^oracle\b|^db2\b"),
    ("ada", "adb", r"^ada\b|^gnat\b"),
    ("algol68", "a68", r"^alg(?:ol)?\s*68\b"),
    ("assembly", "asm", r"^assembly\b|^(?:gas(?:32|64|arm)|nasm(?:64)?|llc)$"),
    ("awk", "awk", r"^awk\b"),
    ("brainfuck", "bf", r"^brainf(?:uc|88)k\b"),
    ("clojure", "clj", r"^clojure\b"),
    ("cobol", "cob", r"cobol"),
    ("coffeescript", "coffee", r"^coffee(?:\s*script)?\b"),
    ("fsharp", "fs", r"^f(?:#|sharp)"),
    ("fortran", "f90", r"fortran"),
    ("forth", "fs", r"^forth\b"),
    ("groovy", "groovy", r"^groovy\b"),
    ("hack", "hack", r"^hack\b"),
    ("intercal", "i", r"^intercal\b|^ick$"),
    ("julia", "jl", r"^julia\b"),
    ("lean", "lean", r"^lean(?:\s*4)?\b"),
    ("lolcode", "lol", r"^lolcode\b"),
    ("objective-c", "m", r"^objective[\s-]*c\b|^objc\b"),
    ("octave", "m", r"octave"),
    ("pike", "pike", r"^pike\b"),
    ("prolog", "pl", r"^prolog\b"),
    ("r", "r", r"^r\b"),
    ("scheme", "scm", r"^scheme\b|^(?:gnu\s+)?guile\b"),
    ("sed", "sed", r"^sed\b"),
    ("smalltalk", "st", r"smalltalk"),
    ("tcl", "tcl", r"^tcl\b"),
    ("turing", "t", r"^turing\b"),
    ("vbnet", "vb", r"^vb\.?net\b|^visual\s*basic\b"),
    ("verilog", "v", r"verilog"),
    ("algol68", "a68", r"^algol\s*68\b"),
    ("apl", "apl", r"^apl\b"),
    ("forth", "fth", r"^forth\b"),
    ("gerbil", "ss", r"^gerbil\b"),
    ("modula2", "mod", r"^modula[- ]2\b"),
    ("odin", "odin", r"^odin\b"),
    ("prolog", "pl", r"^prolog\b"),
    ("simula", "sim", r"^simula\b"),
    ("snobol", "sno", r"^snobol\b"),
    ("zig", "zig", r"^zig\b"),
    ("whitespace", "ws", r"^whitespace\b"),
    ("zig", "zig", r"^zig\b"),
    ("text", "txt", r"^(?:plain[\s-]*text|text)$"),
    ("c", "c", r"^(?:(?:gnu\s*|clang\s*|visual\s+)?c(?:\b|\d)|gcc\b)"),
)

LANGUAGE_LABELS = {
    "algl68": "algol 68", "bf": "brainfuck", "cbl": "cobol", "ccl": "common lisp", "clang": "c",
    "clpp14": "c++14", "clpp17": "c++17", "clpp20": "c++20", "clpp23": "c++23",
    "f95": "fortran 95", "hask": "haskell", "monocs": "c#", "monofs": "f#", "monovb": "vb.net",
    "pas": "pascal", "pc": "c", "pcpp03": "c++03", "pcpp11": "c++11", "pro": "prolog",
    "rkt": "racket", "ruby18": "ruby 1.8", "scm": "scheme", "tur": "turing", "v8js": "javascript", "vc": "c++",
}


def language(value):
    label = value.strip().casefold()
    label = LANGUAGE_LABELS.get(label, label)
    for name, extension, pattern in LANGUAGES:
        if re.search(pattern, label):
            return name, extension
    return slug(value), "txt"


@dataclass
class ProblemStatement:
    body: str
    metadata: dict[str, str] = field(default_factory=dict)


@dataclass
class Submission:
    judge: str
    submission_id: str
    problem_id: str
    problem_name: str
    submitted_at: datetime
    language: str
    url: str
    problem_url: str
    contest_id: str = ""
    contest_name: str = ""
    problem_index: str = ""
    score: float | None = None
    runtime: float | None = None
    memory: float | None = None
    code: str | None = None
    statement: str | None = None
    verdict: str = "accepted"
    problem_metadata: dict[str, str] = field(default_factory=dict)
    runtime_percentile: float | None = None
    memory_percentile: float | None = None

    def __post_init__(self):
        self.submitted_at = timestamp(self.submitted_at)

    def fields(self, mode, handle):
        lang, ext = language(self.language)
        return {
            "judge": self.judge, "handle": slug(handle), "mode": mode,
            "contest_id": slug(self.contest_id) if self.contest_id else "practice",
            "contest_slug": slug(self.contest_name or self.contest_id or "practice"),
            "problem_id": slug(self.problem_id), "problem_slug": slug(self.problem_name),
            "problem_name": " ".join(self.problem_name.split()), "title": " ".join(self.problem_name.split()),
            "problem_index": re.sub(r"[^a-zA-Z0-9_-]", "", self.problem_index),
            "submission_id": slug(self.submission_id), "lang": lang, "ext": ext,
            "language": " ".join(self.language.split()), "url": self.url,
            "problem_url": self.problem_url, "date": self.submitted_at.date().isoformat(),
            "timestamp": self.submitted_at.isoformat(), "score": self.score,
            "runtime": self.runtime, "memory": self.memory,
            "runtime_percentile": self.runtime_percentile, "memory_percentile": self.memory_percentile,
            "verdict": self.verdict,
        }


def number(value):
    try:
        result = float(value)
        return result if 0 <= result < float("inf") else None
    except (TypeError, ValueError):
        return None
