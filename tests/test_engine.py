import io
import json
import os
import tempfile
import unittest
from contextlib import nullcontext, redirect_stderr, redirect_stdout
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from pathlib import Path, PureWindowsPath
from types import SimpleNamespace
from unittest.mock import patch

from test_adapters import FixtureHTTP
from test_experimental_adapters import WebFixtureHTTP, request, response, table

from cp_sync.cli import main
from cp_sync.config import JUDGES, Config, JudgeConfig, load
from cp_sync.engine import run
from cp_sync.git import Git
from cp_sync.http import HTTPError
from cp_sync.judges.codechef import CodeChef
from cp_sync.judges.hackerrank import HackerRank
from cp_sync.judges.spoj import SPOJ
from cp_sync.migration import MIGRATION_MESSAGE, migrate_archive
from cp_sync.model import ProblemStatement, Submission, SyncError, timestamp
from cp_sync.presentation import submission_summary


class FixtureAdapter:
    base = "https://fixture.test"

    def __init__(self, records):
        self.records = records

    def list_submissions(self):
        return self.records

    def source(self, item):
        return item.code

    def statement(self, item):
        return "<p>Statement</p>"


def record(judge, sid, seconds, **kwargs):
    fields = {
        "judge": judge, "submission_id": str(sid), "problem_id": "problem",
        "problem_name": "Problem", "language": "cpp", "url": "https://fixture.test/sub",
        "problem_url": "https://fixture.test/problem", "code": f"// code {sid}",
        "submitted_at": timestamp(seconds),
    }
    return Submission(**(fields | kwargs))


class EngineTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.work = self.root / "archive"
        self.work.mkdir()
        bootstrap = object.__new__(Git)
        bootstrap.root = self.work
        bootstrap.run("init", "-b", "main")
        self.git = Git(self.work)
        self.git.run("config", "user.name", "Fixture")
        self.git.run("config", "user.email", "fixture@example.invalid")
        self.git.run("commit", "--allow-empty", "-m", "root")

    def execute(self, settings, feeds, **options):
        adapters = {name: (lambda _, items=items: FixtureAdapter(items))
                    for name, items in feeds.items()}
        return run(self.git, settings, adapters=adapters, **options)

    def test_windows_paths_allow_vnoj_readme_during_preview(self):
        config = Config([JudgeConfig("vnoj", handle="alice", write_statement=True)])
        with patch("cp_sync.engine.Path", PureWindowsPath), redirect_stdout(io.StringIO()) as output:
            self.assertEqual(self.execute(config, {"vnoj": [record("vnoj", 1, 1700000000)]}, dry_run=True), 0)
        self.assertIn("Would archive platforms/vnoj/problem/solution.cpp", output.getvalue())

    def test_vnoj_browser_html_history_archives_a_clean_statement(self):
        base = "https://oj.vnoi.info"
        settings = Config([JudgeConfig("vnoj", handle="alice", browser_cdp_url="http://127.0.0.1:9222")])
        http = FixtureHTTP(
            (base + "/api/v2/submissions", HTTPError("oj.vnoi.info", 404)),
            (base + "/submissions/user/alice/", """
                <div id="submissions-table"><div class="submission-row" id="120">
                  <div class="state"><span class="status">AC</span><span class="language">C++17</span></div>
                  <div class="name"><a href="/problem/post">A cộng B</a></div>
                  <div class="sub-info"><a href="/user/alice">Alice</a>
                    <span class="time"><span data-iso="2025-01-02T06:00:00+00:00">Jan 2</span></span></div>
                  <div class="sub-usage"><div class="time" title="0.00970587s">0.01s</div></div>
                </div></div>
            """),
            (base + "/src/120/raw", response("int main() {}")),
            (base + "/problem/post", """
                <div id="content-left" class="split-common-content">
                  <div class="content-description screen">
                    <iframe id="raw_problem"></iframe>
                    <p>Read two integers and print their sum.</p>
                    <p><a href="/pdf/post.pdf">Statement PDF</a></p>
                    <object id="pdfContainer" data="/pdf/post.pdf" type="application/pdf"></object>
                    <span class="license">License</span><hr><a class="button clarify">Request clarification</a>
                  </div><div class="comments">Unrelated comment</div>
                </div>
            """),
        )
        with patch("cp_sync.engine.browser_http", return_value=http):
            self.assertEqual(run(self.git, settings), 1)
        self.assertFalse(http.responses)
        folder = self.work / "platforms/vnoj/post-a-cong-b"
        self.assertTrue((folder / "solution.cpp").is_file())
        self.assertEqual(
            (folder / "README.md").read_text(),
            "# A cộng B\n\n[Original problem](https://oj.vnoi.info/problem/post)\n\n"
            "Read two integers and print their sum.\n\n[Statement PDF](https://oj.vnoi.info/pdf/post.pdf)\n",
        )
        self.assertEqual(self.git.run("log", "-1", "--format=%s").strip(), "[VNOJ] post. A cộng B - Runtime 10 ms")

    def test_one_commit_per_accepted_submission_with_original_dates_and_stats(self):
        config = Config([
            JudgeConfig("atcoder", handle="alice", write_statement=True),
            JudgeConfig("dmoj", handle="alice", max_submissions=1, languages=["python"]),
        ], stats_readme="README.md", author_name="Archive Test")
        earlier = record("dmoj", 1, 1700000000, language="Python 3")
        later = record("atcoder", 2, 1700000600)
        feeds = {"atcoder": [later], "dmoj": [
            record("dmoj", 3, 1700000002, language="JAVA"), earlier,
        ]}
        self.assertEqual(self.execute(config, feeds, dry_run=True), 0)
        self.assertFalse((self.work / "platforms").exists())
        self.assertEqual(self.execute(config, feeds), 2)
        log = self.git.run("log", "--reverse", "--format=%at %ct %an %s", "HEAD~2..HEAD")
        self.assertEqual(log.splitlines(), [
            "1700000000 1700000000 Archive Test [DMOJ] problem. Problem",
            "1700000600 1700000600 Archive Test [AtCoder] problem. Problem",
        ])
        self.assertEqual((self.work / "platforms/atcoder/problem/README.md").read_text(),
                         "# Problem\n\n[Original problem](https://fixture.test/problem)\n\n<p>Statement</p>\n")
        self.assertIn("| dmoj | 1 |", (self.work / "README.md").read_text())
        self.assertEqual(self.execute(config, feeds), 0)
        self.assertEqual(self.git.run("status", "--porcelain"), "")

    def test_archived_text_and_git_blobs_use_lf(self):
        settings = Config([JudgeConfig("dmoj", handle="alice")], stats_readme="README.md")
        stats = self.work / settings.stats_readme
        stats.write_bytes(b"# Archive\r\n\rFirst paragraph\r\n")
        self.git.run("add", "--", settings.stats_readme)
        self.git.run("commit", "-m", "Add existing stats README")
        item = record("dmoj", 1, 1700000000, code="// café\r\n\rint main() {\n}\r\n")
        with patch.object(FixtureAdapter, "statement", return_value=ProblemStatement("One\r\n\rTwo\nThree")):
            self.assertEqual(self.execute(settings, {"dmoj": [item]}), 1)

        solution = "platforms/dmoj/problem/solution.cpp"
        statement = "platforms/dmoj/problem/README.md"
        self.assertEqual((self.work / solution).read_bytes(), "// café\n\nint main() {\n}\n".encode("utf-8"))
        self.assertEqual((self.work / statement).read_bytes(),
                         b"# Problem\n\n[Original problem](https://fixture.test/problem)\n\nOne\n\nTwo\nThree\n")
        self.assertTrue(stats.read_bytes().startswith(b"# Archive\n\nFirst paragraph\n"))
        for relative in (solution, statement, settings.state_file, settings.stats_readme):
            with self.subTest(relative=relative):
                contents = (self.work / relative).read_bytes()
                self.assertNotIn(b"\r", contents)
                self.assertEqual(self.git.run("rev-parse", f"HEAD:{relative}"),
                                 self.git.run("hash-object", "--no-filters", relative))

    def test_matching_existing_solution_ignores_line_endings(self):
        settings = Config([JudgeConfig("aizu", handle="alice", mode="all-accepted")])
        solution = self.work / "platforms/aizu/problem/solution-1.cpp"
        solution.parent.mkdir(parents=True)
        solution.write_bytes(b"// first\n// second\n")
        self.git.run("add", "--", solution.relative_to(self.work).as_posix())
        self.git.run("commit", "-m", "Add solution without a checkpoint")
        item = record("aizu", 1, 1700000000, code="// first\r\n// second\r")
        self.assertEqual(self.execute(settings, {"aizu": [item]}), 0)
        self.assertEqual(self.git.run("status", "--porcelain"), "")

    def test_commit_subject_metrics_and_workflow_actor_identity(self):
        config_path = self.work / "cp-sync.yml"
        config_path.write_text(
            "judges: {leetcode: {handle: alice}, codeforces: {handle: alice, mode: all-accepted, verdicts: all}}"
        )
        with patch.dict(os.environ, {"GITHUB_ACTOR": "owner", "GITHUB_ACTOR_ID": "42"}, clear=True):
            config = load(config_path, action_inputs=True)
        config_path.unlink()
        submitted = int((datetime.now(UTC) - timedelta(days=304)).timestamp())
        accepted = record("leetcode", 1, submitted, runtime=432, memory=22.2,
                          runtime_percentile=22.8, memory_percentile=98.08,
                          problem_index="3860", problem_name="Resulting String After Adjacent Removals")
        rejected = record("codeforces", 2, submitted + 1, verdict="wrong_answer", runtime=0,
                          contest_id="1950", problem_index="A")
        self.assertEqual(self.execute(config, {"leetcode": [accepted], "codeforces": [rejected]}), 2)
        self.assertEqual(self.git.run("log", "--reverse", "--format=%s", "HEAD~2..HEAD").splitlines(), [
            "[LeetCode] 3860. Resulting String After Adjacent Removals - Runtime 432 ms (22.80%), Memory 22.2 MB (98.08%)",
            "[Codeforces] 1950A. Problem - Wrong Answer - Runtime 0 ms",
        ])
        self.assertEqual(
            self.git.run("log", "-1", "--format=%an <%ae> %cn <%ce> %at %ct", "HEAD^").strip(),
            f"owner <42+owner@users.noreply.github.com> owner <42+owner@users.noreply.github.com> {submitted} {submitted}",
        )

    def test_kattis_archives_best_accepted_solution_and_statement_as_owner(self):
        config = Config([JudgeConfig("kattis", handle="alice")],
                        author_name="Archive Owner", author_email="42+owner@users.noreply.github.com")
        fields = {
            "problem_id": "hello", "problem_name": "Hello, World!",
            "problem_url": "https://open.kattis.com/problems/hello",
        }
        fast = record("kattis", 1, 1700000000, language="Python 3", runtime=0.01, **fields)
        slow = record("kattis", 2, 1700000001, runtime=0.20, **fields)
        rejected = record("kattis", 3, 1700000002, verdict="wrong_answer", runtime=0, **fields)
        image = "https://open.kattis.com/assets/diagram.png"
        png = b"\x89PNG\r\n\x1a\nexample"
        with patch.object(FixtureAdapter, "statement", return_value=f"![Diagram]({image})"), patch(
            "cp_sync.images.StatementImages.fetch", return_value=("png", png),
        ) as fetch:
            self.assertEqual(self.execute(config, {"kattis": [slow, rejected, fast]}), 1)
        fetch.assert_called_once_with(image)
        folder = self.work / "platforms/kattis/hello-hello-world"
        self.assertEqual([path.name for path in folder.glob("solution.*")], ["solution.py"])
        self.assertEqual((folder / "solution.py").read_text(), "// code 1\n")
        asset, = folder.glob("images/*.png")
        self.assertEqual(asset.read_bytes(), png)
        self.assertEqual((folder / "README.md").read_text(),
                         f"# Hello, World!\n\n[Original problem]({fast.problem_url})\n\n"
                         f"![Diagram](images/{asset.name})\n")
        self.assertEqual(self.git.run("log", "-1", "--format=%an <%ae> %at %ct %s").strip(),
                         "Archive Owner <42+owner@users.noreply.github.com> 1700000000 1700000000 "
                         "[Kattis] hello. Hello, World! - Runtime 0.01 s")

    def test_codechef_recent_activity_archives_titled_solution_statement_and_image(self):
        base = "https://www.codechef.com"
        accepted = '<span title="accepted"><img src="https://cdn.codechef.com/misc/tick-icon.gif" alt="status icon"></span>'

        def activity(index, rows):
            def check(url, kwargs):
                self.assertEqual(url, base + "/recent/user")
                self.assertEqual(kwargs, {"params": {"page": index, "user_handle": "alice"},
                                          "headers": {"Cookie": "session=fixture"}})
            return check, {"max_page": 2, "content": f"""
                <table class="dataTable"><thead><tr><th>Time</th><th>Problem</th><th>Result</th>
                <th>Lang</th><th>Solution</th></tr></thead><tbody>{rows}</tbody></table>
                """}

        def row(sid, date, result, language):
            return f"""<tr><td title="{date}"><i class="fa-clock-o"></i></td>
                       <td><a href="/START86A/problems/TREESAREFUN">TREESAREFUN</a></td>
                       <td title="(100)">{result}</td><td>{language}</td>
                       <td><a href="/viewsolution/{sid}">View</a></td></tr>"""

        def source(url, kwargs):
            self.assertEqual(url, base + "/viewplaintext/12")
            self.assertEqual(kwargs, {"headers": {"Cookie": "session=fixture"}})

        http = FixtureHTTP(
            (base + "/users/alice", '<section class="problems-solved"><h3>Contests</h3>No links</section>'),
            activity(0, row(13, "09:50 PM 19/04/23", accepted, "C++17")),
            activity(1, row(12, "08:50 PM 19/04/23", accepted, "PYTH 3")
                     + row(11, "07:50 PM 19/04/23", '<span title="wrong answer">WA</span>', "C")),
            (source, SimpleNamespace(text="<pre>print(1)\n</pre>", headers={"Content-Type": "text/html"})),
            (base + "/api/contests/START86A/problems/TREESAREFUN", {
                "status": "success", "problem_code": "TREESAREFUN", "problem_name": "Trees Are Fun",
                "body": ('<h3>Problem Statement</h3><p>Count the trees.</p>'
                         '<img alt="Tree" src="/assets/tree.png">'
                         '<aside>All submissions for this problem are available.</aside>'),
            }),
        )
        config_path = self.root / "cp-sync-codechef.yml"
        config_path.write_text("{}")
        with patch.dict(os.environ, {
            "CP_SYNC_INPUT_CODECHEF_HANDLE": "alice", "CP_SYNC_INPUT_CODECHEF_COOKIE": "session=fixture",
            "GITHUB_ACTOR": "owner", "GITHUB_ACTOR_ID": "42",
        }, clear=True), patch("cp_sync.images.StatementImages.fetch", return_value=("png", b"image")) as fetch:
            config = load(config_path, action_inputs=True)
            self.assertEqual(run(self.git, config, adapters={"codechef": lambda judge: CodeChef(judge, http)}), 1)
        folder = self.work / "platforms/codechef/treesarefun-trees-are-fun"
        self.assertEqual((folder / "solution.py").read_text(), "print(1)\n")
        image, = (folder / "images").iterdir()
        self.assertEqual(image.read_bytes(), b"image")
        self.assertEqual((folder / "README.md").read_text(), (
            f"# Trees Are Fun\n\n[Original problem]({base}/START86A/problems/TREESAREFUN)\n\n"
            f"### Problem Statement\n\nCount the trees.\n\n![Tree](images/{image.name})\n"
        ))
        fetch.assert_called_once_with(base + "/assets/tree.png")
        submitted = int(datetime(2023, 4, 19, 15, 20, tzinfo=UTC).timestamp())
        self.assertEqual(self.git.run("log", "-1", "--format=%at %ct %an <%ae> %s").strip(),
                         f"{submitted} {submitted} "
                         "owner <42+owner@users.noreply.github.com> [CodeChef] TREESAREFUN. Trees Are Fun")
        self.assertFalse(http.responses)

    def test_public_preview_reports_metadata_but_cannot_write(self):
        config = Config([JudgeConfig("codeforces", handle="alice", public_only=True)])
        item = record("codeforces", 1, 1700000000, code=None)
        with self.assertRaisesRegex(SyncError, "requires dry-run"):
            self.execute(config, {"codeforces": [item]})
        with redirect_stdout(io.StringIO()) as output:
            self.assertEqual(self.execute(config, {"codeforces": [item]}, dry_run=True), 0)
        self.assertIn("Would archive public metadata for codeforces submission 1", output.getvalue())
        self.assertEqual(self.git.run("status", "--porcelain"), "")

    def test_each_judge_puts_its_problem_code_before_the_title(self):
        cases = {
            "leetcode": ("LeetCode", "two-sum", "1", {"problem_index": "0001"}),
            "codeforces": ("Codeforces", "1950-A", "1950A", {"contest_id": "1950", "problem_index": "A"}),
            "atcoder": ("AtCoder", "abc300_a", "ABC300 A", {"contest_id": "abc300"}),
            "hackerrank": ("HackerRank", "30-arrays", "30-arrays", {}),
            "dmoj": ("DMOJ", "ccc24j1", "ccc24j1", {}),
            "vnoj": ("VNOJ", "nkflow", "nkflow", {}),
            "cses": ("CSES", "1068", "1068", {}),
            "aizu": ("Aizu", "ITP1_1_A", "ITP1_1_A", {}),
            "library-checker": ("Library Checker", "aplusb", "aplusb", {}),
            "yukicoder": ("yukicoder", "3823", "3823", {}),
            "kattis": ("Kattis", "hello", "hello", {}),
            "timus": ("Timus", "1000", "1000", {}),
            "spoj": ("SPOJ", "TEST", "TEST", {}),
            "codechef": ("CodeChef", "FLOW001", "FLOW001", {}),
            "kilonova": ("Kilonova", "91", "91", {}),
        }
        self.assertEqual(set(cases), set(JUDGES))
        for judge, (label, problem_id, code, fields) in cases.items():
            with self.subTest(judge=judge):
                item = record(judge, 1, 1700000000, problem_id=problem_id, **fields)
                self.assertEqual(submission_summary(item), f"[{label}] {code}. Problem")

    def test_atcoder_commit_subject_uses_contest_and_task_label(self):
        settings = Config([JudgeConfig("atcoder", handle="alice")])
        cases = [
            ("abc487", "abc487_g", "", "D///v///s///ble", "ABC487 G"),
            ("arc232", "arc232_a", "", "Two in the Range", "ARC232 A"),
            ("cf17-final", "cf17_final_i", "", "Full Tournament", "CF17-FINAL I"),
            ("arc058", "arc058_a", "C", "Iroha's Obsession", "ARC058 C"),
            ("abs", "abc086_a", "", "Product", "abc086_a"),
        ]
        records = [
            record("atcoder", i, 1700000000 + i, contest_id=contest, problem_id=problem,
                   problem_index=index, problem_name=title, runtime=135)
            for i, (contest, problem, index, title, _) in enumerate(cases)
        ]
        self.assertEqual(self.execute(settings, {"atcoder": records}), len(cases))
        log = self.git.run("log", "--reverse", "--format=%s", f"HEAD~{len(cases)}..HEAD")
        self.assertEqual(log.splitlines(), [
            f"[AtCoder] {label}. {title} - Runtime 135 ms" for _, _, _, title, label in cases
        ])
        self.assertTrue((self.work / "platforms/atcoder/abc487-g-d-v-s-ble/solution.cpp").is_file())

    def test_spoj_best_solution_from_authenticated_status(self):
        base = SPOJ.base_url
        cookie = {"Cookie": "fixture_session=stub; autologin=stub"}

        def row(sid, runtime, result="accepted"):
            return f"""<tr><td class="kol1">{sid}</td>
            <td class="kol2"><time datetime="2025-05-04T20:00:00+02:00">20:00</time></td>
            <td><a href="/problems/TEST/">TEST</a></td>
            <td class="kol4">{result}</td><td class="kol5">{runtime}</td>
            <td></td><td class="kol7">PYTH 3.12</td></tr>"""

        page = (Path(__file__).parent / "fixtures" / "spoj-test.html").read_text()
        http = WebFixtureHTTP(
            (request(base + "/status/alice/", headers=cookie),
             table(row(11, 0.02) + row(10, 0.01) + row(9, 0.0, "wrong answer"), 'class="problems"')),
            (request(base + "/files/src/plain/10", method="GET", headers=cookie), HTTPError("www.spoj.com", 404)),
            (request(base + "/files/src/10/", method="GET", headers=cookie), response("<p>Not raw</p>", "text/html")),
            (request(base + "/files/src/save/10", method="GET", headers=cookie), response("print(1)\r\n")),
            (request(base + "/problems/TEST/", headers=cookie), page),
        )
        settings = Config([JudgeConfig("spoj", handle="alice")],
                          author_name="Archive Owner", author_email="owner@example.invalid")
        with patch.dict(os.environ, {"SPOJ_COOKIE": cookie["Cookie"], "SPOJ_PASSWORD": ""}), patch(
            "cp_sync.engine.StatementImages.fetch", return_value=("png", b"fixture-image"),
        ) as fetch:
            self.assertEqual(run(self.git, settings, adapters={"spoj": lambda judge: SPOJ(judge, http)}), 1)
        fetch.assert_called_once_with(base + "/content/test-diagram.png")
        self.assertFalse(http.responses)
        folder = self.work / "platforms" / "spoj" / "test-life-the-universe-and-everything"
        self.assertEqual(sorted(p.name for p in folder.iterdir()), ["README.md", "images", "solution.py"])
        self.assertEqual((folder / "solution.py").read_text(), "print(1)\n")
        self.assertEqual((folder / "solution.py").read_bytes(), b"print(1)\n")
        readme = (folder / "README.md").read_text()
        self.assertTrue(readme.startswith("# Life, the Universe, and Everything\n"))
        self.assertIn("Stop reading when you see 42.", readme)
        image, = (folder / "images").iterdir()
        self.assertIn(f"![Sample diagram](images/{image.name})", readme)
        self.assertEqual(image.read_bytes(), b"fixture-image")
        self.assertNotIn("Problem navigation", readme)
        self.assertNotIn("not part of the statement", readme)
        self.assertEqual(
            self.git.run("log", "-1", "--format=%at %ct %an <%ae> %s").strip(),
            "1746381600 1746381600 Archive Owner <owner@example.invalid> "
            "[SPOJ] TEST. Life, the Universe, and Everything - Runtime 0.01 s",
        )

    def test_git_and_state_preserve_the_utc_instant_from_an_explicit_offset(self):
        settings = Config([JudgeConfig("atcoder", handle="alice", mode="all-accepted")])
        item = record("atcoder", 1, 1700000000,
                      submitted_at=datetime.fromisoformat("2025-05-04T00:30:00.123456+09:00"))
        self.assertEqual(self.execute(settings, {"atcoder": [item]}), 1)
        raw = self.git.run("cat-file", "commit", "HEAD").splitlines()
        for key in ("author", "committer"):
            self.assertTrue(next(line for line in raw if line.startswith(key + " ")).endswith(" 1746286200 +0000"))
        state = json.loads((self.work / settings.state_file).read_text())
        entry = next(iter(state["archives"].values()))["1"]
        self.assertEqual(entry["submitted_at"], "2025-05-03T15:30:00.123456+00:00")

    def test_latest_modes_respect_date_filter_custom_paths_and_cli_dry_run(self):
        settings = self.root / "settings.yml"
        settings.write_text("""judges:
  aizu:
    handle: alice
    since: 2023-11-14T22:13:20Z
    mode: latest
    path_template: solutions/{judge}/{problem_id}/{date}-{file}
  library-checker:
    handle: alice
    mode: latest-per-language
""")
        records = {
            "aizu": [
                record("aizu", 1, 1699999999, problem_id="excluded"),
                record("aizu", 2, 1700000000), record("aizu", 3, 1700000001, language="Python"),
            ],
            "library-checker": [
                record("library-checker", 4, 1700000000),
                record("library-checker", 5, 1700000005, language="C++23"),
                record("library-checker", 6, 1700000002, language="Rust"),
            ],
        }
        args = ["--config", str(settings), "--workspace", str(self.work)]
        head = self.git.run("rev-parse", "HEAD")
        factories = {name: (lambda _, items=items: FixtureAdapter(items))
                     for name, items in records.items()}
        with patch.dict("cp_sync.engine.ADAPTERS", factories):
            self.assertEqual(main(args + ["--dry-run", "--push"]), 0)
            self.assertEqual(self.git.run("rev-parse", "HEAD"), head)
            self.assertEqual(self.git.run("status", "--porcelain"), "")
            self.assertEqual(main(args), 0)
        self.assertEqual(sorted(self.git.run("ls-files").splitlines()), [
            ".cp-sync/state.json",
            "platforms/library-checker/problem/README.md",
            "platforms/library-checker/problem/solution-5.cpp",
            "platforms/library-checker/problem/solution-6.rs",
            "solutions/aizu/problem/2023-11-14-solution-3.py",
            "solutions/aizu/problem/README.md",
        ])
        self.assertEqual(self.git.run("log", "--format=%s", "HEAD~3..HEAD").splitlines(), [
            "[Library Checker] problem. Problem", "[Library Checker] problem. Problem", "[Aizu] problem. Problem",
        ])

    def test_best_replaces_managed_file_across_languages_only_with_a_better_result(self):
        settings = Config([JudgeConfig("atcoder", handle="alice", mode="best")])
        original = record("atcoder", 1, 1700000000, runtime=40, memory=10)
        slow = record("atcoder", 2, 1700000020, score=100, runtime=50, memory=1)
        fast = record("atcoder", 3, 1699999999, language="Rust", runtime=10)
        self.assertEqual(self.execute(settings, {"atcoder": [slow, original]}), 1)
        self.assertTrue((self.work / "platforms/atcoder/problem/solution.cpp").is_file())
        self.assertEqual(self.execute(settings, {"atcoder": [fast, slow, original]}), 1)
        self.assertFalse((self.work / "platforms/atcoder/problem/solution.cpp").exists())
        self.assertTrue((self.work / "platforms/atcoder/problem/solution.rs").is_file())
        self.assertEqual(self.git.run("log", "-1", "--format=%at %ct").strip(), "1699999999 1699999999")
        self.assertEqual(self.execute(settings, {"atcoder": [fast, slow, original]}), 0)

    def test_default_best_is_accepted_then_runtime_memory_and_earliest(self):
        judge = JudgeConfig("aizu", handle="alice", verdicts=("all",), write_statement=False)
        items = [
            record("aizu", 1, 1700000001, runtime=8, memory=4),
            record("aizu", 2, 1700000002, runtime=8, memory=4),
            record("aizu", 3, 1700000000, runtime=8, memory=9),
            record("aizu", 4, 1700000000, runtime=9, memory=1),
            record("aizu", 5, 1700000000, runtime=1, memory=1, verdict="wrong_answer"),
            record("aizu", 6, 1700000000, runtime=10, memory=1, language="Python"),
            record("aizu", 7, 1700000003, runtime=7, memory=1, language="Python"),
        ]
        self.assertEqual(self.execute(Config([judge]), {"aizu": items[:-1]}), 1)
        solution = self.work / "platforms/aizu/problem/solution.cpp"
        self.assertEqual(solution.read_text(), "// code 1\n")
        self.assertEqual(self.execute(Config([judge]), {"aizu": list(reversed(items[:-1]))}), 0)
        judge.mode = "best-per-language"
        self.assertEqual(self.execute(Config([judge]), {"aizu": items}), 2)
        self.assertEqual((solution.parent / "solution-1.cpp").read_text(), "// code 1\n")
        self.assertEqual((solution.parent / "solution-7.py").read_text(), "// code 7\n")

    def test_best_promotes_accepted_program_and_removes_previous_text_answer(self):
        settings = Config([JudgeConfig("hackerrank", handle="alice", mode="best")])
        text = record("hackerrank", 1, 1700000000, contest_id="master", language="Text", code="0 1", runtime=1)
        wrong = record("hackerrank", 2, 1700000001, contest_id="master", verdict="wrong_answer", runtime=2)
        program = record("hackerrank", 3, 1700000002, contest_id="master", runtime=50)
        self.assertEqual(self.execute(settings, {"hackerrank": [text, wrong]}), 1)
        folder = self.work / "platforms/hackerrank/master/problem"
        self.assertEqual((folder / "solution.txt").read_text(), "0 1\n")
        migrate_archive(self.git, settings, adapters={"hackerrank": lambda _: FixtureAdapter([text, wrong])})
        self.assertEqual((folder / "solution.txt").read_text(), "0 1\n")
        self.assertEqual(self.execute(settings, {"hackerrank": [text, wrong, program]}), 1)
        self.assertFalse((folder / "solution.txt").exists())
        self.assertFalse((folder / "solution-1.txt").exists())
        self.assertEqual((folder / "solution.cpp").read_text(), "// code 3\n")
        state = json.loads((self.work / settings.state_file).read_text())
        self.assertEqual({row["id"] for rows in state["archives"].values() for row in rows.values()}, {"3"})
        self.assertEqual(self.execute(settings, {"hackerrank": [text, wrong, program]}), 0)

    def test_latest_keeps_attempts_apart_and_writes_header_after_shebang(self):
        config = Config([JudgeConfig("aizu", handle="alice", mode="latest", verdicts=("all",),
                                    solution_header=True, write_statement=False,
                                    path_template="archive/{problem_id}/main.{ext}")])
        items = [
            record("aizu", 1, 1700000001, language="Python", code="#!/bin/python3\n# coding: utf-8\nprint(1)"),
            record("aizu", 2, 1700000002, language="Python", verdict="wrong_answer"),
            record("aizu", 3, 1700000003, language="Python", verdict="wrong_answer"),
        ]
        feeds = {"aizu": items}
        self.assertEqual(self.execute(config, feeds), 2)
        folder = self.work / "archive/problem"
        source = (folder / "main.py").read_text()
        self.assertTrue(source.startswith("#!/bin/python3\n# coding: utf-8\n# Problem:"))
        self.assertIn("# Verdict: accepted\n", source)
        self.assertIn("# Submitted at: 2023-11-14T22:13:21+00:00\n", source)
        self.assertIn("# Verdict: wrong_answer\n", (folder / "main-wrong_answer.py").read_text())
        self.assertFalse((folder / "README.md").exists())
        self.assertEqual(self.execute(config, feeds), 0)

    def test_latest_uses_fractional_timestamps_and_reads_whole_second_state_ranks(self):
        config = Config([JudgeConfig("aizu", handle="alice", mode="latest")])
        older = record("aizu", 9, 1700000000.1)
        newer = record("aizu", 1, 1700000000.9)
        self.assertEqual(self.execute(config, {"aizu": [older, newer]}), 1)
        state_path = self.work / ".cp-sync/state.json"
        state = json.loads(state_path.read_text())
        entry = next(iter(next(iter(state["archives"].values())).values()))
        self.assertEqual(entry["id"], "1")
        entry["rank"][-3] = 1700000000
        state_path.write_text(json.dumps(state))
        self.git.run("add", "--", ".cp-sync/state.json")
        self.git.run("commit", "-m", "simulate an existing whole-second rank")
        self.assertEqual(self.execute(config, {"aizu": [older, newer]}), 0)

    def test_leetcode_keeps_unknown_languages_with_the_same_extension_apart(self):
        config = Config([JudgeConfig("leetcode", handle="alice", mode="latest-per-language")])
        feeds = {"leetcode": [record("leetcode", 1, 1700000000, language="Example Lang One"),
                              record("leetcode", 2, 1700000001, language="Example Lang Two")]}
        self.assertEqual(self.execute(config, feeds), 2)
        folder = self.work / "platforms/leetcode/problem-problem"
        self.assertTrue((folder / "solution-1.txt").is_file())
        self.assertTrue((folder / "solution-2.txt").is_file())

    def test_rejects_colliding_slots_even_in_preview_or_with_identical_source(self):
        judge = JudgeConfig("aizu", handle="alice", mode="all-accepted", path_template="archive/solution.cpp")
        config = Config([judge])
        first = record("aizu", 1, 1700000000)
        second = record("aizu", 2, 1700000001, code=first.code)
        feeds = {"aizu": [first, second]}
        with self.assertRaisesRegex(SyncError, "owned by another slot"):
            self.execute(config, feeds, dry_run=True)
        self.assertEqual(self.execute(config, {"aizu": [first]}), 1)
        with self.assertRaisesRegex(SyncError, "owned by another slot"):
            self.execute(config, feeds)
        judge.mode = "latest"
        with self.assertRaisesRegex(SyncError, "owned by another slot"):
            self.execute(config, feeds)
        judge.path_template = "archive/{mode}/solution.cpp"
        self.assertEqual(self.execute(config, feeds), 1)
        self.assertEqual(self.execute(config, feeds), 0)

    def test_verdict_backfill_and_statement_failure_are_incremental(self):
        judge = JudgeConfig("aizu", handle="alice", mode="all-accepted")
        config = Config([judge])
        feeds = {"aizu": [record("aizu", 1, 1700000001),
                          record("aizu", 2, 1700000002, verdict="wrong_answer"),
                          record("aizu", 3, 1700000003, verdict="runtime_error")]}
        with patch.object(FixtureAdapter, "statement", side_effect=SyncError("blocked")) as fetch:
            self.assertEqual(self.execute(config, feeds), 1)
            fetch.assert_called_once()
            fetch.reset_mock()
            judge.verdicts = ("all",)
            self.assertEqual(self.execute(config, feeds), 2)
            fetch.assert_called_once()
        self.assertTrue((self.work / "platforms/aizu/problem/solution-1.cpp").exists())
        self.assertTrue((self.work / "platforms/aizu/problem/solution-2.cpp").exists())
        self.assertTrue((self.work / "platforms/aizu/problem/solution-3.cpp").exists())

    def test_initial_migration_keeps_existing_tracks_and_uses_legacy_leetcode_layout(self):
        paths = {
            "platforms/leetcode/0001-two-sum/solution.cpp": "// legacy LC",
            "platforms/codeforces/contests/619571-contest-619571/A-example/5.cpp": "// legacy CF",
            "platforms/hackerrank/master/problem/6.cpp": "// legacy HR",
        }
        for path, code in paths.items():
            dest = self.work / path
            dest.parent.mkdir(parents=True, exist_ok=True)
            dest.write_text(code)
        self.git.run("add", "--", *paths)
        self.git.run("commit", "-m", "[LeetCode Archive Sync] - Two Sum", env={
            "GIT_AUTHOR_DATE": "2023-11-14T22:13:20+00:00",
            "GIT_COMMITTER_DATE": "2023-11-14T22:13:20+00:00",
        })
        settings = Config([
            JudgeConfig("leetcode", handle="alice", mode="latest-per-language",
                        legacy_commit_prefix="[LeetCode Archive Sync]",
                        path_template="platforms/leetcode/{problem_index}-{problem_slug}/solution.{ext}"),
            JudgeConfig("codeforces", handle="alice", mode="all-accepted"),
            JudgeConfig("hackerrank", handle="alice", mode="all-accepted"),
        ])
        old = record("leetcode", 7, 1700000000, problem_name="Two Sum", problem_id="two-sum",
                     problem_index="0001")
        feeds = {"leetcode": [old],
                 "codeforces": [record("codeforces", 5, 1700000050)],
                 "hackerrank": [record("hackerrank", 6, 1700000055)]}
        self.assertEqual(self.execute(settings, feeds), 0)
        self.assertEqual({path: (self.work / path).read_text() for path in paths}, paths)
        new = record("leetcode", 8, 1700000100, problem_name="Two Sum", problem_id="two-sum",
                     problem_index="0001")
        self.assertEqual(self.execute(settings, feeds | {"leetcode": [old, new]}), 1)
        self.assertEqual((self.work / next(iter(paths))).read_text(), "// code 8\n")

    def test_deleting_a_solution_keeps_the_sync_checkpoint(self):
        settings = Config([JudgeConfig("aizu", handle="alice", mode="all-accepted", write_statement=False)])
        feeds = {"aizu": [record("aizu", 1, 1700000000)]}
        path = "platforms/aizu/problem/solution-1.cpp"
        self.assertEqual(self.execute(settings, feeds), 1)
        state = (self.work / settings.state_file).read_bytes()
        self.git.run("rm", path)
        self.git.run("commit", "-m", "Delete the archived solution")
        head = self.git.run("rev-parse", "HEAD")
        with patch.object(FixtureAdapter, "source", side_effect=AssertionError("source requested")):
            self.assertEqual(self.execute(settings, feeds), 0)
        self.assertEqual(self.git.run("rev-parse", "HEAD"), head)
        self.assertFalse((self.work / path).exists())
        self.assertEqual((self.work / settings.state_file).read_bytes(), state)

    def test_migration_preserves_bytes_remaps_checkpoint_and_resumes_readmes(self):
        settings = Config([JudgeConfig("hackerrank", handle="alice", mode="all-accepted")])
        records = [record("hackerrank", 1, 1700000000, language="Text", code="7", runtime=10, contest_id="master"),
                   record("hackerrank", 2, 1700000001, runtime=20, contest_id="master"),
                   record("hackerrank", 3, 1700000002, problem_id="other", contest_id="master")]
        old = "platforms/hackerrank/master/problem"
        self.assertEqual(self.execute(settings, {"hackerrank": records}), 3)
        self.git.run("rm", f"{old}/README.md", "platforms/hackerrank/master/other/README.md")
        self.git.run("commit", "-m", "Remove statements")
        settings.migration_refresh_from = self.git.run("rev-parse", "HEAD").strip()
        dirty = self.work / old / "README.md"
        dirty.write_text('<div class="challenge-body-html">Legacy content</div>')
        self.git.run("add", "--", dirty.relative_to(self.work).as_posix())
        self.git.run("commit", "-m", "Add the legacy generated statement")
        settings.judges[0].mode = "best"
        settings.migration_statement_limit = 1
        head = self.git.run("rev-parse", "HEAD")
        adapter = FixtureAdapter([replace(records[0], code=None), *records[1:]])
        adapter.details = lambda item: replace(item, code="7")
        migration = {"hackerrank": lambda _: adapter}
        with redirect_stdout(io.StringIO()) as log:
            migrate_archive(self.git, settings, dry_run=True, adapters=migration)
        self.assertIn("statements rendered=1", log.getvalue())
        self.assertIn(f"Would write {old}/README.md", log.getvalue())
        self.assertIn("2 existing checkpoint path(s) remapped", log.getvalue())
        self.assertIn(f"Would remove superseded text answer {old}/solution-1.txt", log.getvalue())
        self.assertEqual(self.git.run("rev-parse", "HEAD"), head)
        self.assertFalse((self.work / old / "solution.txt").exists())
        self.assertEqual((self.work / old / "solution-1.txt").read_text(), "7\n")
        migrate_archive(self.git, settings, adapters=migration)
        self.assertFalse((self.work / old / "solution-1.txt").exists())
        state = json.loads((self.work / settings.state_file).read_text())
        self.assertEqual({row["id"] for rows in state["archives"].values() for row in rows.values()}, {"2", "3"})
        self.assertEqual((self.work / old / "solution.cpp").read_text(), "// code 2\n")
        self.assertNotIn("Legacy content", dirty.read_text())
        missing = self.work / "platforms/hackerrank/master/other/README.md"
        self.assertFalse(missing.exists())
        migrate_archive(self.git, settings, adapters=migration)
        self.assertTrue(missing.exists())
        head = self.git.run("rev-parse", "HEAD")
        migrate_archive(self.git, settings, adapters=migration)
        self.assertEqual(self.git.run("rev-parse", "HEAD"), head)
        faster = replace(records[1], submission_id="4", code="// newer", runtime=1)
        self.assertEqual(self.execute(settings, {"hackerrank": records + [faster]}), 1)
        self.assertFalse((self.work / old / "solution-1.txt").exists())
        self.assertEqual((self.work / old / "solution.cpp").read_text(), "// newer\n")

    def test_timus_migration_preserves_sources_and_normal_sync_uses_the_checkpoint(self):
        settings = Config([JudgeConfig("timus", handle="7")], author_name="Archive Owner")
        older = record("timus", 11, 1700000000, problem_id="1000", problem_name="A Plus B", runtime=0.01)
        best = record("timus", 12, 1700000001, problem_id="1000", problem_name="A Plus B",
                      runtime=0.01, memory=256, language="GCC 13.2 x64")
        folder = self.work / "platforms/timus/1000-a-plus-b"
        folder.mkdir(parents=True)
        (folder / "solution.cpp").write_text(older.code + "\n")
        (folder / "12.txt").write_text(best.code + "\n")
        self.git.run("add", "platforms/timus")
        self.git.run("commit", "-m", "Import legacy Timus sources")
        feeds = {"timus": [older, best]}
        migrate_archive(self.git, settings, adapters={"timus": lambda _: FixtureAdapter(feeds["timus"])})
        self.assertEqual((folder / "solution-11.cpp").read_text(), older.code + "\n")
        self.assertEqual((folder / "solution.c").read_text(), best.code + "\n")
        self.assertEqual(sorted(path.name for path in folder.iterdir()),
                         ["README.md", "solution-11.cpp", "solution.c"])
        settings.judges[0].handle = "7AB"
        self.assertEqual(self.execute(settings, feeds), 0)

        new = record("timus", 13, 1700000010, problem_id="1001", problem_name="Reverse Root",
                     runtime=0.015, memory=936, language="GCC 13.2 x64")
        feeds["timus"].append(new)
        self.assertEqual(self.execute(settings, feeds), 1)
        created = self.work / "platforms/timus/1001-reverse-root"
        self.assertEqual(sorted(path.name for path in created.iterdir()), ["README.md", "solution.c"])
        self.assertEqual(self.git.run("log", "-1", "--format=%at %ct %an %s").strip(),
                         "1700000010 1700000010 Archive Owner "
                         "[Timus] 1001. Reverse Root - Runtime 15 ms, Memory 936 KB")
        self.assertNotIn("7ab", (self.work / settings.state_file).read_text().casefold())
        self.assertEqual(self.execute(settings, feeds), 0)

    def test_migration_keeps_programs_and_text_files_that_do_not_match_the_submission(self):
        settings = Config([JudgeConfig("hackerrank", handle="alice", write_statement=False)])
        folder = self.work / "platforms/hackerrank/master/problem"
        folder.mkdir(parents=True)
        (folder / "2.cpp").write_text("// code 2\n")
        for name in ("solution-1.txt", "solution-3.txt"):
            (folder / name).write_text("print(42)\n")
        self.git.run("add", "--", "platforms")
        self.git.run("commit", "-m", "Import legacy solutions")
        program = record("hackerrank", 2, 1700000001, contest_id="master")
        records = [replace(program, submission_id="1", language="Text", code="7"), program,
                   replace(program, submission_id="3", language="Python", code="print(42)")]
        migrate_archive(self.git, settings, adapters={"hackerrank": lambda _: FixtureAdapter(records)})
        self.assertEqual((folder / "solution.cpp").read_text(), "// code 2\n")
        for name in ("solution-1.txt", "solution-3.txt"):
            self.assertEqual((folder / name).read_text(), "print(42)\n")

    def test_migration_matches_leetcode_source_language_and_git_date_without_guessing(self):
        folder = "platforms/leetcode/0001-two-sum"
        for name, source in (("solution-cpp.cpp", "same\n"), ("solution.py", "unique\n"),
                             ("solution-rust.rs", "not in history\n")):
            path = self.work / folder / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(source)
        self.git.run("add", "--", folder)
        self.git.run("commit", "-m", "Import legacy solutions", env={"GIT_AUTHOR_DATE": "@1700000000 +0000"})
        item = record("leetcode", 1, 1700000000, problem_id="two-sum", code="same")
        records = [item, replace(item, submission_id="2", submitted_at=timestamp(1700000001)),
                   replace(item, submission_id="3", code="unique", language="Python")]
        adapter = FixtureAdapter(records)
        settings = Config([JudgeConfig("leetcode", handle="alice", write_statement=False)])
        with patch.object(adapter, "details", side_effect=lambda item: item, create=True):
            with redirect_stdout(io.StringIO()) as log:
                migrate_archive(self.git, settings, adapters={"leetcode": lambda _: adapter})
        self.assertIn("keeping unmatched solution " + folder + "/solution-rust.rs", log.getvalue())
        self.assertEqual((self.work / folder / "solution-1.cpp").read_text(), "same\n")
        self.assertEqual((self.work / folder / "solution-rust.rs").read_text(), "not in history\n")
        state = json.loads((self.work / settings.state_file).read_text())
        self.assertEqual(next(iter(state["archives"].values()))["3"]["path"], folder + "/solution-3.py")

    def test_migration_repairs_only_matching_examples_in_generated_codeforces_readmes(self):
        settings = Config([JudgeConfig("codeforces", handle="alice")], migration_statement_limit=1)
        adapter = FixtureAdapter([])
        adapter.base = "https://codeforces.com"
        adapters = {"codeforces": lambda _: adapter}

        def add_example(index, message):
            folder = self.work / "platforms/codeforces/contests/1873-round" / f"{index}-problem"
            folder.mkdir(parents=True)
            (folder / "solution.cpp").write_text("// source\n")
            readme = folder / "README.md"
            readme.write_text(
                f"# Problem\n\n[Original problem](https://codeforces.com/contest/1873/problem/{index})\n\n"
                "![Local](images/diagram.png)\n\n## Example\n\n### Input\n\n"
                "```\n2\n\n\n\nX.\n\n\n\n.X\n```\n\n### Output\n\n```\n4\n```\n"
            )
            self.git.run("add", "--", folder.relative_to(self.work).as_posix())
            self.git.run("commit", "-m", message)
            return readme

        generated = add_example("A", MIGRATION_MESSAGE)
        manual = add_example("B", "Write my own README")
        changed_source = add_example("C", MIGRATION_MESSAGE)
        original = generated.read_text()
        fixed = "## Example\n\n### Input\n\n```\n2\nX.\n\n .X\n```\n\n### Output\n\n```\n4\n```"
        with patch.object(adapter, "statement", side_effect=[fixed, fixed, fixed.replace("X.", "XX")]) as fetch:
            with redirect_stdout(io.StringIO()) as log:
                migrate_archive(self.git, settings, dry_run=True, adapters=adapters)
            self.assertIn("examples repaired=1", log.getvalue())
            self.assertEqual(generated.read_text(), original)
            migrate_archive(self.git, settings, adapters=adapters)
            migrate_archive(self.git, settings, adapters=adapters)
        self.assertEqual(
            [call.args[0].problem_index for call in fetch.call_args_list], ["A", "A", "C"],
        )
        self.assertEqual(generated.read_text(), original.replace("2\n\n\n\nX.\n\n\n\n.X", "2\nX.\n\n .X"))
        self.assertIn("2\n\n\n\nX.", manual.read_text())
        self.assertIn("2\n\n\n\nX.", changed_source.read_text())

    def test_statement_images_are_committed_and_existing_images_retry(self):
        cfg = Config([JudgeConfig("leetcode", handle="alice")])
        records = [record("leetcode", 1, 1700000000)]
        image = "https://assets.example.test/diagram.png"
        mirror = "https://assets.example.test/mirror.png"
        retry = "https://assets.example.test/retry.png"
        png = b"\x89PNG\r\n\x1a\nexample"
        body = f'![diagram]({image})\n<img alt="mirror" src="{mirror}">\n![retry]({retry})'
        with patch.object(FixtureAdapter, "statement", return_value=body), patch(
            "cp_sync.images.StatementImages.fetch", side_effect=[("png", png), ("png", png), None],
        ) as fetch:
            replay = {"leetcode": records}
            self.assertEqual(self.execute(cfg, replay, dry_run=True), 0)
            fetch.assert_not_called()
            self.assertEqual(self.execute(cfg, replay), 1)
        readme, = self.work.glob("platforms/leetcode/*/README.md")
        asset, = readme.parent.glob("images/*.png")
        relative = f"images/{asset.name}"
        self.assertIn(f"![diagram]({relative})", readme.read_text())
        self.assertIn(f'src="{relative}"', readme.read_text())
        self.assertIn(retry, readme.read_text())
        self.assertEqual(asset.read_bytes(), png)
        self.assertIn(asset.relative_to(self.work).as_posix(), self.git.run("ls-files"))
        with patch("cp_sync.images.StatementImages.fetch", return_value=("png", png)) as fetch:
            migrate_archive(self.git, cfg, adapters={"leetcode": lambda _: FixtureAdapter(records)})
            fetch.assert_called_once_with(retry)
        self.assertIn(f"![retry]({relative})", readme.read_text())
        self.assertEqual(list(readme.parent.glob("images/*.png")), [asset])
        self.assertEqual(self.git.run("status", "--porcelain"), "")

    def test_unlimited_migration_localizes_remaining_images_in_one_run(self):
        readmes = [f"platforms/atcoder/{name}/README.md" for name in ("a", "b", "c")]
        urls = [f"https://assets.example.test/{name}.svg" for name in ("a", "b", "c")]
        svg = b'<svg xmlns="http://www.w3.org/2000/svg"><path d="M0 0h10v10z"/></svg>'
        for path, url in zip(readmes, urls):
            readme = self.work / path
            readme.parent.mkdir(parents=True)
            readme.write_text(f"![diagram]({url})\n")
        self.git.run("add", "--", *readmes)
        self.git.run("commit", "-m", "Archive problem statements")
        config = Config([JudgeConfig("leetcode", handle="alice")], statement_image_limit=0)
        adapters = {"leetcode": lambda _: FixtureAdapter([])}

        def image_response(url, timeout):
            return nullcontext(SimpleNamespace(
                status=200, read1=io.BytesIO(svg).read1,
                getheader=lambda name, default=None: {"Content-Type": "image/svg+xml"}.get(name, default),
            ))

        with patch("cp_sync.images.open_image", side_effect=image_response) as fetch, patch(
            "cp_sync.images.time.sleep",
        ):
            migrate_archive(self.git, config, adapters=adapters)
            fetch.assert_not_called()
            migrate_archive(self.git, replace(config, statement_image_limit=1), adapters=adapters)
            self.assertEqual(fetch.call_count, 1)
            state = self.work / config.state_file
            self.assertEqual(json.loads(state.read_text())["statement_image_cursor"], readmes[0])
            migrate_archive(self.git, replace(config, statement_image_limit="unlimited"), adapters=adapters)
        self.assertEqual([call.args[0] for call in fetch.call_args_list], urls)
        self.assertNotIn("statement_image_cursor", json.loads(state.read_text()))
        for path in readmes:
            readme = self.work / path
            asset, = readme.parent.glob("images/*.svg")
            self.assertEqual(readme.read_text(), f"![diagram](images/{asset.name})\n")
            self.assertEqual(asset.read_bytes(), svg)
            self.assertIn(asset.relative_to(self.work).as_posix(), self.git.run("ls-files"))

    def test_cli_restores_and_pushes_deleted_state_without_solution_commits(self):
        settings = Config([JudgeConfig("aizu", handle="alice", mode="all-accepted", write_statement=False)])
        feeds = {"aizu": [record("aizu", 1, 1700000000), record("aizu", 2, 1700000001)]}
        self.assertEqual(self.execute(settings, feeds), 2)
        state = (self.work / settings.state_file).read_bytes()
        self.git.run("rm", settings.state_file, "platforms/aizu/problem/solution-2.cpp")
        self.git.run("commit", "-m", "Delete the state and one solution")
        deleted_head = self.git.run("rev-parse", "HEAD")
        remote = self.root / "origin.git"
        self.git.run("init", "--bare", "-b", "main", str(remote))
        self.git.run("remote", "add", "origin", str(remote))
        self.git.run("push", "origin", "main")
        config_file = self.root / "settings.yml"
        config_file.write_text("judges: {aizu: {handle: alice, mode: all-accepted, write_statement: false}}")
        args = ["--config", str(config_file), "--workspace", str(self.work), "--push"]
        with (patch.dict("cp_sync.engine.ADAPTERS", {"aizu": lambda _: FixtureAdapter(feeds["aizu"])}),
              patch.object(FixtureAdapter, "source", side_effect=AssertionError("source requested"))):
            self.assertEqual(main(args + ["--dry-run"]), 0)
            self.assertFalse((self.work / settings.state_file).exists())
            self.assertEqual(main(args), 0)
            self.assertEqual(main(args), 0)
        self.assertEqual(self.git.run("rev-list", "--count", f"{deleted_head.strip()}..HEAD").strip(), "1")
        self.assertEqual(self.git.run("diff-tree", "--no-commit-id", "--name-only", "-r", "HEAD").strip(),
                         settings.state_file)
        self.assertEqual((self.work / settings.state_file).read_bytes(), state)
        self.assertFalse((self.work / "platforms/aizu/problem/solution-2.cpp").exists())
        self.assertEqual(self.git.run("rev-parse", "HEAD").split()[0],
                         self.git.run("ls-remote", "origin", "refs/heads/main").split()[0])

    def test_hackerrank_outcomes_persist_expire_and_recover_with_deleted_solutions(self):
        config_file = self.root / "settings.yml"
        config_file.write_text("judges: {hackerrank: {handle: alice, mode: all-accepted, "
                               "write_statement: false, detail_budget_seconds: 900}}")
        config = load(config_file)
        self.assertEqual(config.judges[0].detail_budget_seconds, 900)
        checkpoint = self.work / config.state_file
        rows = [{"id": sid, "hacker_id": 7, "status": "Accepted", "challenge_slug": "strings",
                 "created_at_epoch": 1700000000 + sid, "language": "cpp"} for sid in (3, 2, 1)]

        def execute(responses, now=1700000100, **kwargs):
            with patch.dict(os.environ, {"HR_COOKIE": "fixture"}):
                adapter = HackerRank(config.judges[0])
            calls = []

            def get(path, *args, **kwargs):
                if path.endswith("/profile"):
                    return {"model": {"username": "alice", "id": 7}}
                if path.endswith("/submissions"):
                    return {"models": rows, "total": len(rows)}
                sid = int(path.rsplit("/", 1)[-1])
                calls.append(sid)
                return {"model": responses[sid]}

            with (patch.object(adapter, "get", side_effect=get),
                  patch("cp_sync.judges.hackerrank.time", return_value=now)):
                run(self.git, config, adapters={"hackerrank": lambda _: adapter}, **kwargs)
            return calls

        terminal = {1: {"custom": True}, 2: {"id": 2}}
        rows.pop(0)
        self.assertEqual(execute(terminal, dry_run=True), [1, 2])
        self.assertFalse(checkpoint.exists())
        self.assertEqual(execute(terminal), [1, 2])
        self.assertEqual(self.git.run("show", "-s", "--format=%s").strip(), "Update HackerRank detail outcomes")
        self.assertEqual(self.git.run("diff-tree", "--no-commit-id", "--name-only", "-r", "HEAD").strip(),
                         config.state_file)
        self.assertEqual(execute({}), [])
        rows.append(rows[0] | {"id": 3, "created_at_epoch": 1700000003})
        self.assertEqual(execute({3: {"code": "old solution"}}), [3])
        checkpoint_bytes = checkpoint.read_bytes()
        self.git.run("rm", config.state_file, "platforms/hackerrank/master/strings/solution-3.cpp")
        self.git.run("commit", "-m", "Delete solution and checkpoint")
        self.assertEqual(execute({}), [])
        self.assertEqual(checkpoint.read_bytes(), checkpoint_bytes)
        self.assertFalse((self.work / "platforms/hackerrank/master/strings/solution-3.cpp").exists())
        self.assertEqual(self.git.run("show", "-s", "--format=%s").strip(), "Restore cp-sync archive checkpoint")
        self.assertEqual(execute({1: {"custom": True}, 2: {"code": "newly available"}},
                                 now=1700000100 + 30 * 86400), [1, 2])
        outcomes = next(iter(json.loads(checkpoint.read_text())["hackerrank_outcomes"].values()))
        self.assertEqual([row["reason"] for row in outcomes.values()], ["custom assessment"])

    def test_cli_isolates_judge_failures_and_pushes_even_in_strict_mode(self):
        class BrokenHistory(FixtureAdapter):
            def list_submissions(self):
                yield record("hackerrank", 3, 1700000000)
                raise SyncError("submission history unavailable")

        class BrokenSource(FixtureAdapter):
            def source(self, item):
                raise SyncError("source unavailable")

        config_file = self.root / "settings.yml"
        judges = "judges: {hackerrank: {handle: alice}, codeforces: {handle: alice}, aizu: {handle: alice}}"
        remote = self.root / "origin.git"
        self.git.run("init", "--bare", "-b", "main", str(remote))
        self.git.run("remote", "add", "origin", str(remote))
        self.git.run("push", "origin", "main")
        args = ["--config", str(config_file), "--workspace", str(self.work), "--push"]
        adapters = {
            "hackerrank": lambda _: BrokenHistory([]),
            "codeforces": lambda _: BrokenSource([record("codeforces", 2, 1700000000)]),
            "aizu": lambda _: FixtureAdapter([record("aizu", 1, 1700000001)]),
        }
        with (patch.dict("cp_sync.engine.ADAPTERS", adapters),
              redirect_stdout(io.StringIO()) as output, redirect_stderr(io.StringIO()) as errors):
            config_file.write_text(judges)
            self.assertEqual(main(args + ["--dry-run"]), 0)
            config_file.write_text(judges + "\nfail_on_judge_error: true")
            self.assertEqual(main(args), 1)
        self.assertIn("hackerrank: history failed (submission history unavailable)", output.getvalue())
        self.assertIn("codeforces: source failed (source unavailable)", output.getvalue())
        self.assertIn("judge synchronization failed: codeforces, hackerrank", errors.getvalue())
        self.assertEqual(self.git.run("ls-files").splitlines(),
                         [".cp-sync/state.json", "platforms/aizu/problem/README.md", "platforms/aizu/problem/solution.cpp"])
        self.assertEqual(self.git.run("rev-parse", "HEAD").split()[0],
                         self.git.run("ls-remote", "origin", "refs/heads/main").split()[0])

    def test_new_problem_folders_use_titles_without_moving_existing_archives(self):
        settings = Config([JudgeConfig("aizu", handle="alice", mode="all-accepted", solution_header=True)])
        existing = self.work / "platforms/aizu/0001/README.md"
        existing.parent.mkdir(parents=True)
        existing.write_text("Existing statement")
        self.git.run("add", str(existing.relative_to(self.work)))
        self.git.run("commit", "-m", "Existing ID-only directory")
        old = record("aizu", 1, 1700000000, problem_id="0001", problem_name="Old Problem")
        new = record("aizu", 2, 1700000001, problem_id="0002", problem_name="Café & Graphs")
        with patch.object(FixtureAdapter, "statement", return_value=ProblemStatement(
            "Statement text.", {"Time limit": "1 sec", "Tags": "graphs"},
        )):
            self.assertEqual(self.execute(settings, {"aizu": [old, new]}), 2)
        self.assertTrue((existing.parent / "solution-1.cpp").exists())
        self.assertEqual(existing.read_text(), "Existing statement")
        folder = self.work / "platforms/aizu/0002-cafe-graphs"
        self.assertIn("// Problem: Café & Graphs\n// Problem URL: https://fixture.test/problem\n// Submission ID: 2\n",
                      (folder / "solution-2.cpp").read_text())
        self.assertIn("# Café & Graphs\n\n[Original problem]", (folder / "README.md").read_text())
        self.assertIn("- **Time limit:** 1 sec\n- **Tags:** graphs", (folder / "README.md").read_text())
        renamed = record("aizu", 3, 1700000002, problem_id="0002", problem_name="A New Title")
        self.assertEqual(self.execute(settings, {"aizu": [renamed]}), 1)
        self.assertTrue((folder / "solution-3.cpp").exists())

    def test_deleted_legacy_leetcode_path_is_skipped_before_downloading_source(self):
        path = "platforms/leetcode/0001-two-sum/solution.cpp"
        solution = self.work / path
        solution.parent.mkdir(parents=True)
        solution.write_text("// legacy")
        self.git.run("add", path)
        self.git.run("commit", "-m", "[LeetCode Archive Sync] Two Sum",
                     env={"GIT_COMMITTER_DATE": "2023-11-14T22:13:20+00:00"})
        self.git.run("rm", path)
        self.git.run("commit", "-m", "Delete the legacy solution")
        head = self.git.run("rev-parse", "HEAD")
        settings = Config([JudgeConfig(
            "leetcode", handle="alice", mode="latest-per-language", legacy_commit_prefix="[LeetCode Archive Sync]",
        )])
        old = record("leetcode", 1, 1700000000, problem_name="Two Sum", problem_id="two-sum")
        other = record("leetcode", 2, 1700000000, problem_name="Another Problem", problem_id="another-problem")
        with (patch.object(FixtureAdapter, "prefetch_problem_indices", create=True) as prefetch,
              patch.object(FixtureAdapter, "problem_index", return_value="0001", create=True),
              patch.object(FixtureAdapter, "source", side_effect=AssertionError("source requested"))):
            self.assertEqual(self.execute(settings, {"leetcode": [old]}), 0)
        prefetch.assert_called_once_with([old])
        self.assertEqual(self.git.run("rev-parse", "HEAD"), head)
        self.assertFalse(solution.exists())
        self.assertFalse((self.work / settings.state_file).exists())
        with patch.object(FixtureAdapter, "problem_index", return_value="0002", create=True):
            self.assertEqual(self.execute(settings, {"leetcode": [other]}), 1)
        self.assertTrue((self.work / "platforms/leetcode/0002-another-problem/solution-2.cpp").exists())

    def test_limit_can_resume_and_missing_source_is_not_checkpointed(self):
        settings = Config([JudgeConfig("atcoder", handle="alice", mode="all-accepted", max_submissions=1)])
        missing = record("atcoder", 1, 1700000000, code=None)
        second = record("atcoder", 2, 1700000001)
        third = record("atcoder", 3, 1700000002)
        self.assertEqual(self.execute(settings, {"atcoder": [third, second, missing]}), 1)
        self.assertEqual(self.execute(settings, {"atcoder": [third, second, missing]}), 1)
        state = json.loads((self.work / ".cp-sync/state.json").read_text())
        entries = next(iter(state["archives"].values()))
        self.assertEqual(set(entries), {"2", "3"})
        self.assertEqual(self.execute(settings, {"atcoder": [record("atcoder", 1, 1700000000)]}), 1)

    def test_rejects_symlinks_and_unrelated_existing_outputs(self):
        settings = Config([JudgeConfig("atcoder", handle="alice", path_template="outside/{file}")])
        (self.work / "outside").symlink_to(self.root, target_is_directory=True)
        self.git.run("add", "--", "outside")
        self.git.run("commit", "-m", "add symlink")
        with self.assertRaisesRegex(SyncError, "symlink"):
            self.execute(settings, {"atcoder": [record("atcoder", 1, 1700000000)]})
        self.assertFalse((self.root / "1.cpp").exists())
        settings.judges[0].path_template = "occupied.cpp"
        (self.work / "occupied.cpp").write_text("manual code")
        self.git.run("add", "--", "occupied.cpp")
        self.git.run("commit", "-m", "add manual solution")
        with self.assertRaisesRegex(SyncError, "refusing to overwrite"):
            self.execute(settings, {"atcoder": [record("atcoder", 1, 1700000000)]})
        self.assertEqual((self.work / "occupied.cpp").read_text(), "manual code")

    def test_rejected_push_rebases_and_preserves_both_dates(self):
        remote = self.root / "origin.git"
        other = self.root / "other"
        self.git.run("init", "--bare", "-b", "main", str(remote))
        self.git.run("remote", "add", "origin", str(remote))
        self.git.push()
        self.git.run("clone", str(remote), str(other))
        upstream = Git(other)
        upstream.run("config", "user.name", "Upstream")
        upstream.run("config", "user.email", "upstream@example.invalid")
        (other / "upstream.txt").write_text("upstream")
        upstream.run("add", "--", "upstream.txt")
        upstream.run("commit", "-m", "unrelated upstream change")
        upstream.push()
        settings = Config([JudgeConfig("atcoder", handle="alice")])
        self.execute(settings, {"atcoder": [record("atcoder", 1, 1700000000)]})
        self.git.push(settings)
        self.assertTrue((self.work / "upstream.txt").exists())
        self.assertEqual(self.git.run("log", "-1", "--format=%at %ct %cn").strip(),
                         "1700000000 1700000000 cp-sync[bot]")
        upstream.run("fetch", "origin", "main")
        self.assertEqual(self.git.run("rev-parse", "HEAD"), upstream.run("rev-parse", "FETCH_HEAD"))


class ConfigTests(unittest.TestCase):
    def test_statement_image_limit_accepts_yaml_and_action_override(self):
        config = "judges:\n  aizu: {handle: alice}\n"
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / "config.yml"
            path.write_text(config)
            self.assertEqual(load(path).statement_image_limit, 100)
            path.write_text(config + "statement_image_limit: unlimited\n")
            self.assertEqual(load(path).statement_image_limit, "unlimited")
            for override, expected in (("", "unlimited"), ("0", 0), ("10", 10), ("unlimited", "unlimited")):
                with self.subTest(override=override), patch.dict(
                    os.environ, {"CP_SYNC_INPUT_STATEMENT_IMAGE_LIMIT": override},
                ):
                    self.assertEqual(load(path, action_inputs=True).statement_image_limit, expected)
            for invalid in ("-1", "true", "none", "1.5", "'10'"):
                with self.subTest(invalid=invalid):
                    path.write_text(config + f"statement_image_limit: {invalid}\n")
                    with self.assertRaisesRegex(SyncError, "statement_image_limit"):
                        load(path)

    def test_cli_rejects_invalid_config_without_using_git_or_network(self):
        cases = [
            ("unknown: {handle: alice}", "unknown"),
            ("yukicoder: {handle: 123}", "handle must be a string"),
            ("aizu: {handle: alice, mode: unknown}", "mode must be one of"),
            ("library-checker: {handle: alice, public_only: true}", "supported only for Codeforces"),
            ("aizu: {handle: alice, since: invalid}", "must be an ISO date"),
            ("dmoj: {handle: alice, credentials: {cookie: not-an-env-name}}", "environment variable names"),
        ]
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / "config.yml"
            for entry, message in cases:
                with self.subTest(entry=entry):
                    path.write_text(f"judges:\n  {entry}\n")
                    with redirect_stderr(io.StringIO()) as output:
                        self.assertEqual(main(["--config", str(path)]), 1)
                    self.assertIn(message, output.getvalue())

    def test_migration_example_parses_with_repository_variables(self):
        path = Path(__file__).resolve().parents[1] / "examples/competitive-programming.cp-sync.yml"
        with patch.dict(os.environ, {
            "LEETCODE_HANDLE": "my-leetcode", "CF_HANDLE": "my-codeforces", "HR_USERNAME": "my-hr",
        }):
            config = load(path)
        self.assertEqual([judge.handle for judge in config.judges], ["my-leetcode", "my-codeforces", "my-hr"])
        self.assertEqual(config.judges[0].max_submissions, 150)
