import contextlib, io, os, pathlib, shutil, subprocess, sys, tempfile, unittest
from unittest import mock
from pathlib import Path

import skills

GOOD = "---\nname: {n}\ndescription: >\n  does a thing\n---\n1. step\n\nOn error: stop.\n"


class T(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        skills.REPO = self.tmp / "repo"
        self.dst = self.tmp / "dst"
        self.mk("ok", GOOD.format(n="ok"))

    def tearDown(self):
        skills.LANG = "en"

    def cap(self, *argv):
        """run main() with argv; return (exit code, stdout, stderr)"""
        sys.argv = ["skills.py", *argv]
        out, err, rc = io.StringIO(), io.StringIO(), 0
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            try:
                skills.main()
            except SystemExit as e:
                rc = e.code if isinstance(e.code, int) else 1
        return rc, out.getvalue(), err.getvalue()

    def mk(self, n, text):
        (skills.REPO / n).mkdir(parents=True, exist_ok=True)
        (skills.REPO / n / "SKILL.md").write_text(text, encoding="utf-8")

    def run_cli(self, *args):
        sys.argv = ["skills.py", *args, "--dest", str(self.dst)] if args[0] in ("add", "remove") else ["skills.py", *args]
        try:
            skills.main()
            return 0
        except SystemExit as e:
            return e.code if isinstance(e.code, int) else 1  # sys.exit("msg") counts as failure

    def test_lint(self):
        self.assertEqual(skills.lint("ok"), [])
        self.mk("bad", "---\nname: other\ndescription:\n---\n" + "x\n" * 500)
        msgs = " ".join(m for _, m in skills.lint("bad"))
        self.assertIn("name must equal", msgs)
        self.assertIn("empty description", msgs)
        self.assertIn("limit <500", msgs)

    def test_add_conflict_remove(self):
        self.assertEqual(self.run_cli("add", "ok", "--agent", "claude"), 0)
        self.assertEqual(self.run_cli("add", "ok", "--agent", "claude"), 0)  # clean -> update
        (self.dst / "ok" / "SKILL.md").write_text("edited", encoding="utf-8")
        self.assertEqual(self.run_cli("add", "ok", "--agent", "claude"), 1)  # user edit protected
        self.assertEqual(self.run_cli("remove", "ok", "--agent", "claude"), 1)
        self.assertEqual((self.dst / "ok" / "SKILL.md").read_text(encoding="utf-8"), "edited")

    def test_foreign_and_bad_name(self):
        (self.dst / "ok").mkdir(parents=True)
        self.assertEqual(self.run_cli("add", "ok", "--agent", "claude"), 1)  # not ours
        self.assertEqual(self.run_cli("add", "../x", "--agent", "claude"), 1)

    def test_source_junction_refused(self):
        link = skills.REPO / "ok" / "jn"
        try:
            ok = subprocess.run(["cmd", "/c", "mklink", "/J", str(link), str(self.tmp)], capture_output=True).returncode == 0
        except FileNotFoundError:
            ok = False
        if not ok:
            self.skipTest("cannot create junction")
        self.assertEqual(self.run_cli("add", "ok", "--agent", "claude"), 1)
        self.assertFalse((self.dst / "ok").exists())

    def test_user_empty_dir_counts_as_modified(self):
        self.assertEqual(self.run_cli("add", "ok", "--agent", "claude"), 0)
        (self.dst / "ok" / "mine").mkdir()
        self.assertEqual(self.run_cli("remove", "ok", "--agent", "claude"), 1)
        self.assertTrue((self.dst / "ok" / "mine").is_dir())

    def test_source_root_junction_refused(self):
        outside = self.tmp / "outside"
        outside.mkdir()
        (outside / "SKILL.md").write_text(GOOD.format(n="evil"), encoding="utf-8")
        try:
            ok = subprocess.run(["cmd", "/c", "mklink", "/J", str(skills.REPO / "evil"), str(outside)], capture_output=True).returncode == 0
        except FileNotFoundError:
            ok = False
        if not ok:
            self.skipTest("cannot create junction")
        self.assertEqual(self.run_cli("add", "evil", "--agent", "claude"), 1)
        self.assertFalse((self.dst / "evil").exists())

    def test_failed_update_keeps_old_install(self):
        self.assertEqual(self.run_cli("add", "ok", "--agent", "claude"), 0)
        self.mk("ok", GOOD.format(n="ok") + "v2\n")
        with mock.patch.object(shutil, "copytree", side_effect=OSError("disk full")):
            with self.assertRaises(OSError):
                self.run_cli("add", "ok", "--agent", "claude")
        self.assertNotIn("v2", (self.dst / "ok" / "SKILL.md").read_text(encoding="utf-8"))
        self.assertEqual(self.run_cli("remove", "ok", "--agent", "claude"), 0)  # still recognised as clean
        self.assertFalse(list(self.dst.glob(".ok.*")))

    def test_link_inside_install_is_reported_as_conflict(self):
        self.assertEqual(self.run_cli("add", "ok", "--agent", "claude"), 0)
        try:
            ok = subprocess.run(["cmd", "/c", "mklink", "/J", str(self.dst / "ok" / "jn"), str(self.tmp)], capture_output=True).returncode == 0
        except FileNotFoundError:
            ok = False
        if not ok:
            self.skipTest("cannot create junction")
        err = io.StringIO()
        with contextlib.redirect_stderr(err):
            self.assertEqual(self.run_cli("remove", "ok", "--agent", "claude"), 1)
        self.assertIn("CONFLICT", err.getvalue())
        self.assertTrue((self.dst / "ok" / "SKILL.md").is_file())

    def test_users_hidden_dir_is_never_touched(self):
        mine = self.dst / ".ok.tmp"
        mine.mkdir(parents=True)
        (mine / "keep.txt").write_text("mine", encoding="utf-8")
        self.assertEqual(self.run_cli("add", "ok", "--agent", "claude"), 0)
        self.assertEqual((mine / "keep.txt").read_text(encoding="utf-8"), "mine")

    def test_failed_swap_leaves_no_staging_dir(self):
        self.assertEqual(self.run_cli("add", "ok", "--agent", "claude"), 0)
        with mock.patch.object(pathlib.Path, "rename", side_effect=OSError("locked")):
            with self.assertRaises(OSError):
                self.run_cli("add", "ok", "--agent", "claude")
        self.assertEqual([p.name for p in self.dst.iterdir() if p.name.startswith(".ok.")], [])

    def test_lint_block_scalar_description(self):
        body = "---\nname: {n}\n{d}---\n1. x\nerror\n"
        for n, d, empty in [("p0", "description: |\n", True), ("p1", "description: |\n  hi\n", False),
                            ("f0", "description: >\n", True), ("k0", "description: |\nfoo: bar\n", True),
                            ("pl", "description: hello\n", False)]:
            self.mk(n, body.format(n=n, d=d))
            self.assertEqual(any("empty description" in m for _, m in skills.lint(n)), empty, n)

    def test_report_html(self):
        self.mk("bad", "---\nname: bad\ndescription: <script>alert(1)</script> & co\n---\n" + "x\n" * 500)
        out = self.tmp / "r.html"
        with mock.patch.object(skills, "AGENTS", {"claude": self.dst, "codex": self.tmp / "none"}):
            self.assertEqual(self.run_cli("add", "ok", "--agent", "claude"), 0)
            sys.argv = ["skills.py", "report", "--out", str(out)]
            skills.main()
        page = out.read_text(encoding="utf-8")
        self.assertNotIn("<script>", page)            # escaped, not injected
        self.assertIn("&lt;script&gt;", page)
        self.assertIn("limit &lt;500", page)          # lint error shown for the bad skill
        self.assertIn('class="ok">clean', page)       # installed copy recognised
        self.assertIn('class="na">absent', page)      # codex side not installed

    def test_report_survives_broken_inputs(self):
        (skills.REPO / "empty").mkdir()
        (skills.REPO / "empty" / "SKILL.md").write_text("", encoding="utf-8")
        (skills.REPO / "binary").mkdir()
        (skills.REPO / "binary" / "SKILL.md").write_bytes(b"\xff\xfe\x00bad")
        self.mk("nested", "---\nname: nested\ndescription: real one\nmetadata:\n  note: not a description\n---\n1. x\nerror\n")
        (self.dst).mkdir()
        (self.dst / ".skillmkt.json").write_text("{not json", encoding="utf-8")
        (self.dst / "ok").mkdir()
        out = self.tmp / "r2.html"
        with mock.patch.object(skills, "AGENTS", {"claude": self.dst}):
            sys.argv = ["skills.py", "report", "--out", str(out)]
            skills.main()
        page = out.read_text(encoding="utf-8")
        for name in ("empty", "binary", "nested", "ok"):
            self.assertIn(f"<code>{name}</code>", page)   # every skill still gets a row
        self.assertIn("real one", page)
        self.assertNotIn("not a description", page)         # description stops at the next top-level key

    def test_zh_tw_cli_and_fallback(self):
        self.mk("bare", "---\nname: bare\ndescription: d\n---\njust do it\n")
        rc, out, _ = self.cap("--lang", "zh-TW", "lint", "bare")
        self.assertIn("沒有編號步驟", out)
        self.assertNotIn("no numbered steps", out)
        self.assertEqual(self.cap("lint", "bare")[1].count("no numbered steps"), 1)  # default stays English
        with mock.patch.dict(os.environ, {"SKILLMKT_LANG": "zh-TW"}):
            self.assertIn("沒有編號步驟", self.cap("lint", "bare")[1])             # env var selects language
        skills.LANG = "zh-TW"
        self.assertEqual(skills.tr("never translated {x}", x=1), "never translated 1")  # unknown text falls back

    def test_zh_tw_conflict_and_states(self):
        self.assertEqual(self.run_cli("add", "ok", "--agent", "claude"), 0)
        (self.dst / "ok" / "SKILL.md").write_text("edited", encoding="utf-8")
        rc, _, err = self.cap("--lang", "zh-TW", "add", "ok", "--agent", "claude", "--dest", str(self.dst))
        self.assertEqual(rc, 1)                       # protection is language independent
        self.assertIn("衝突", err)
        self.assertIn("本機已修改", err)

    def test_zh_tw_report(self):
        out = self.tmp / "zh.html"
        with mock.patch.object(skills, "AGENTS", {"claude": self.dst}):
            self.assertEqual(self.cap("--lang", "zh-TW", "report", "--out", str(out))[0], 0)
            page = out.read_text(encoding="utf-8")
            self.assertIn('<html lang="zh-Hant">', page)
            self.assertIn("通過", page)
            self.assertIn("未安裝", page)
            self.cap("report", "--out", str(out))
            self.assertIn('<html lang="en">', out.read_text(encoding="utf-8"))

    def run_on(self, stream):
        sys.argv = ["skills.py", "--lang", "zh-TW", "list"]
        with contextlib.redirect_stdout(stream):
            skills.main()
            stream.flush()

    def test_unencodable_console_does_not_crash(self):
        raw = io.BytesIO()
        console = io.TextIOWrapper(raw, encoding="ascii")  # a console that cannot show Chinese (keep a ref: GC would close raw)
        self.run_on(console)
        self.assertIn(b"ok claude=", raw.getvalue())
        self.assertIn(b"\\u672a", raw.getvalue())  # backslash escape keeps the character identifiable (not '?')

    def test_users_own_error_handler_is_respected(self):
        out = io.TextIOWrapper(io.BytesIO(), encoding="ascii", errors="ignore")
        self.run_on(out)
        self.assertEqual(out.errors, "ignore")


if __name__ == "__main__":
    unittest.main()
