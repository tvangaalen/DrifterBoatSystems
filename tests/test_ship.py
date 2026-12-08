"""tools/ship.py: which tests a change needs, what a deploy restarts, and the changelog's Unreleased section (pure functions)."""
import sys, unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "tools"))
import ship  # noqa: E402

LOG = "# Changelog\n\n## 1.1\n\n### 1.1.0 — 2026-11-03\n\n- The meter.\n\n## 1.0\n\n### 1.0.0 — 2026-11-02\n\n- Base.\n"


class Tests(unittest.TestCase):
    def test_page_module_runs_only_its_browser_tests(self):
        p = ship.test_plan(["web/energy.js"])
        self.assertEqual((p["suites"], p["ui"], p["typecheck"], p["ruff"]), ([], "overview|energy-|Engine ECU", True, []))

    def test_shared_web_runs_every_browser_test(self):
        for f in ("web/app.css", "web/core/app.js", "tests/ui/pages.spec.ts", "tools/mock_upstreams.py"):
            self.assertEqual(ship.test_plan([f])["ui"], "all", f)

    def test_stage_takes_deleted_files_too(self):
        """A change with a deleted file (deleted by hand, or already staged as deleted by git revert) is staged without
        git add's "pathspec did not match" (the revert of 2026-12-01 stopped there). A scratch repository, local only."""
        import subprocess, tempfile
        d = Path(tempfile.mkdtemp())
        g = lambda *a: subprocess.run(["git", *a], cwd=d, check=True, capture_output=True, text=True).stdout
        g("init", "-q"); g("config", "user.email", "t@example.invalid"); g("config", "user.name", "t"); g("config", "core.hooksPath", "nohooks")   # privacy: ok - made-up address
        for f in ("a.py", "b.py", "c.py"): (d / f).write_text(f)
        g("add", "-A"); g("commit", "-q", "-m", "base")
        (d / "a.py").unlink()                                   # deleted, not staged
        g("rm", "-q", "b.py")                                   # deleted and staged (as git revert leaves it)
        (d / "c.py").write_text("changed"); (d / "new.py").write_text("new")
        ship.stage(["a.py", "b.py", "c.py", "new.py"], cwd=d)
        self.assertEqual(sorted(g("diff", "--cached", "--name-status").split("\n")[:-1]), ["A\tnew.py", "D\ta.py", "D\tb.py", "M\tc.py"])

    def test_python_suites(self):
        self.assertEqual(ship.test_plan(["drifter.py"])["suites"], ["backup", "gateway", "watchdog"])
        self.assertEqual(ship.test_plan(["modules/guard/guard/core.py"])["suites"], ["guard", "guard-api"])
        self.assertIn("anchor", ship.test_plan(["common/net.py"])["suites"])
        self.assertEqual(ship.test_plan(["tests/test_verify_live.py"])["suites"], ["verify-live"])
        self.assertEqual(ship.test_plan(["modules/energy/mastervolt/soc.py"])["ruff"], ["modules/energy"])
        self.assertEqual(ship.test_plan(["uv.lock"])["suites"], sorted(ship.ALL))

    def test_runs_that_passed_with_the_same_files_are_not_run_again(self):
        files, prints = ["drifter.py", "web/enginelog.js"], {"drifter.py": "1", "web/enginelog.js": "2"}
        need = ship.units_needed(files, prints, {}, "H")
        self.assertEqual(need, {"backup", "gateway", "watchdog", "browser", "typecheck", "ruff:."})
        green = {u: {"head": "H", "files": {f: prints[f] for f in files if u in ship.units(ship.test_plan([f]))}} for u in need}
        self.assertEqual(ship.units_needed(files, prints, green, "H"), set())                                  # all passed: nothing
        self.assertEqual(ship.units_needed(files, {**prints, "web/enginelog.js": "3"}, green, "H"), {"browser", "typecheck"})   # only the page changed
        self.assertEqual(ship.units_needed(["web/enginelog.js"], prints, green, "H"), set())     # drifter.py back as committed: the page's runs never covered it
        two = {"web/enginelog.js": "2", "web/energy.js": "5"}
        g2 = {u: {"head": "H", "files": two} for u in ("browser", "typecheck")}
        self.assertEqual(ship.units_needed(["web/enginelog.js"], two, g2, "H"), {"browser", "typecheck"})   # energy.js back as committed: run again
        self.assertEqual(ship.units_needed(files, prints, green, "other"), need)                               # another commit: all again

    def test_docs_only_runs_nothing_heavy(self):
        p = ship.test_plan(["README.md", "docs/RUNBOOK.md"])
        self.assertEqual((p["suites"], p["ui"], p["typecheck"]), ([], None, False))

    def test_restarts(self):
        self.assertEqual(ship.restart_plan(["web/energy.js", "web/app.css", "CHANGELOG.md"]), ([], []))
        self.assertEqual(ship.restart_plan(["drifter.py", "modules/energy/mastervolt/soc.py"])[0], ["energy", "gateway"])
        self.assertEqual(ship.restart_plan(["modules/anchor/CHANGELOG.md", "modules/anchor/test_anchor.py"])[0], [])
        self.assertEqual(ship.restart_plan(["common/service.py"])[0], ["anchor", "guard", "washer", "enginelog", "hvac"])
        mods, todo = ship.restart_plan(["drifterd.py", "uv.lock"])
        self.assertEqual(mods, []); self.assertEqual(len(todo), 2)              # never done by ship.py itself

    def test_unreleased_lines_collect_at_the_top(self):
        t = ship.add_unreleased(LOG, "First change.")
        self.assertTrue(t.startswith("# Changelog\n\n## Unreleased\n\n- First change.\n\n## 1.1\n"), t)
        t = ship.add_unreleased(t, "Second change.")
        self.assertIn("## Unreleased\n\n- First change.\n- Second change.\n\n## 1.1\n", t)

    def test_release_moves_unreleased_under_its_minor(self):
        t = ship.add_unreleased(ship.add_unreleased(LOG, "One."), "Two.")
        out, notes = ship.cut_release(t, "1.1.1", "2026-11-04")
        self.assertEqual(notes, "- One.\n- Two.")
        self.assertTrue(out.startswith("# Changelog\n\n## 1.1\n\n### 1.1.1 — 2026-11-04\n\n- One.\n- Two.\n\n### 1.1.0"), out)
        out, _ = ship.cut_release(t, "1.2.0", "2026-11-04")
        self.assertTrue(out.startswith("# Changelog\n\n## 1.2\n\n### 1.2.0 — 2026-11-04\n\n- One.\n- Two.\n\n## 1.1\n"), out)
        with self.assertRaises(SystemExit): ship.cut_release(LOG, "1.1.1", "2026-11-04")


if __name__ == "__main__":
    unittest.main()
