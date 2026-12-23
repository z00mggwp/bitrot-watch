import contextlib
import io
import json
import os
import shutil
import tempfile
import unittest
from pathlib import Path

import bitrot_watch as bw


class Watch(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name, "archive")
        (self.root / "şarkı").mkdir(parents=True)
        for name in ("a.txt", "b.txt", "şarkı/c.txt"):
            (self.root / name).write_text(f"content of {name}", "utf-8")
        self.assertEqual(self.cli("start", self.root)[0], 0)

    def cli(self, *args):
        out = io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
            return bw.main([str(a) for a in args]), out.getvalue()

    def rot(self, name):
        """Flip one bit and restore the date, like a failing disk."""
        p = self.root / name
        st = p.stat()
        data = bytearray(p.read_bytes())
        data[3] ^= 1
        p.write_bytes(data)
        os.utime(p, ns=(st.st_atime_ns, st.st_mtime_ns))

    def test_clean(self):
        code, out = self.cli("check", self.root)
        self.assertEqual(code, 0)
        self.assertIn("3 files are unchanged", out)
        self.assertEqual(self.cli("start", self.root)[0], 2)

    def test_check_json_is_an_untruncated_report(self):
        self.rot("a.txt")
        (self.root / "b.txt").rename(self.root / "moved.txt")
        (self.root / "şarkı" / "new.txt").write_text("new", "utf-8")
        code, out = self.cli("check", self.root, "--json", "--limit", 0)
        self.assertEqual(code, 1)
        self.assertEqual(json.loads(out), {
            "ok": 1,
            "damaged": ["a.txt"],
            "changed": [],
            "missing": [],
            "new": ["şarkı/new.txt"],
            "moved": [["b.txt", "moved.txt"]],
            "unreadable": [],
        })

    def test_update_json_reports_changes_and_updates_the_record(self):
        (self.root / "a.txt").write_text("edited with a new size", "utf-8")
        code, out = self.cli("update", self.root, "--json")
        self.assertEqual(code, 0)
        self.assertEqual(json.loads(out)["changed"], ["a.txt"])
        code, out = self.cli("check", self.root, "--json")
        self.assertEqual(code, 0)
        self.assertEqual(json.loads(out)["ok"], 3)
        self.assertEqual(json.loads(out)["changed"], [])

    def test_json_error_has_no_report_on_stdout(self):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = bw.main(["check", str(self.root / "nope"), "--json"])
        self.assertEqual(code, 2)
        self.assertEqual(out.getvalue(), "")
        self.assertIn("is not a folder", err.getvalue())

    def test_damage_is_reported_until_restored(self):
        good = (self.root / "a.txt").read_bytes()
        self.rot("a.txt")
        code, out = self.cli("check", self.root)
        self.assertEqual(code, 1)
        self.assertIn("DAMAGED", out)
        self.assertEqual(self.cli("update", self.root)[0], 1)
        self.assertEqual(self.cli("check", self.root)[0], 1)
        (self.root / "a.txt").write_bytes(good)
        self.assertEqual(self.cli("check", self.root)[0], 0)

    def test_normal_changes_are_not_damage(self):
        (self.root / "a.txt").write_text("edited and longer than before", "utf-8")
        (self.root / "b.txt").rename(self.root / "moved.txt")
        (self.root / "new.txt").write_text("new", "utf-8")
        r, _ = bw.compare(self.root, bw.load(self.root))
        self.assertEqual((r.changed, r.moved, r.new, r.missing, r.damaged), (["a.txt"], [("b.txt", "moved.txt")], ["new.txt"], [], []))
        self.assertEqual(self.cli("update", self.root)[0], 0)
        self.assertIn("4 files are unchanged", self.cli("check", self.root)[1])

    def test_missing(self):
        (self.root / "a.txt").unlink()
        code, out = self.cli("check", self.root)
        self.assertEqual(code, 1)
        self.assertIn("Missing (1)", out)

    def test_second_copy(self):
        copy = Path(self.tmp.name, "copy")
        shutil.copytree(self.root, copy)
        self.assertEqual(self.cli("compare", self.root, copy)[0], 0)
        (copy / "a.txt").write_text("x", "utf-8")
        (copy / "b.txt").unlink()
        code, out = self.cli("compare", self.root, copy)
        self.assertEqual(code, 1)
        self.assertIn("different  a.txt", out)
        self.assertIn("missing    b.txt", out)

    def test_damaged_record_is_noticed(self):
        path = self.root / bw.RECORD
        path.write_text(path.read_text("utf-8").replace('"size": ', '"size": 1', 1), "utf-8")
        code, out = self.cli("check", self.root)
        self.assertEqual(code, 2)
        self.assertIn("itself damaged", out)
        self.assertEqual(self.cli("check", self.root / "nope")[0], 2)


if __name__ == "__main__":
    unittest.main()
