"""Tests for counting a contender's lines of code."""

from __future__ import annotations

import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

HARNESS = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(HARNESS))

from code_lines import code_lines, count  # noqa: E402


class Count(unittest.TestCase):
    def test_leaves_out_blanks_and_comments(self) -> None:
        self.assertEqual(count("// a\n\n/// b\nlet x = 1; // c\n  /* d\n e */\n/* f */\n}\n"), 2)

    def test_leaves_out_inline_tests_only(self) -> None:
        tests = "#[cfg(test)]\nmod tests {\n    fn a() {\n    }\n}\n"
        self.assertEqual(count("fn a() {}\n" + tests + "fn b() {}\n"), 2)

    def test_refuses_test_code_it_cannot_leave_out(self) -> None:
        for source in (
            "#[cfg(test)]\nfn a() {}\n",
            "    #[cfg(test)]\n    mod a {\n    }\n",
            "#[cfg(test)]\nmod a {\n",
        ):
            with self.subTest(source), self.assertRaises(ValueError):
                count(source)


class CodeLines(unittest.TestCase):
    def test_counts_program_files_and_shared_folders_once(self) -> None:
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            subprocess.run(["git", "init", "-q", folder], check=True)
            files = {
                ".gitignore": "bin/\n", "a/go/x/main.go": "1\n2\n", "a/go/x/main_test.go": "1\n", "a/go/bin/gen.go": "1\n",
                "a/go/tests/t.go": "1\n", "a/b/core_tests.blood": "1\n", "a/b/package.blood": "1\n", "a/b/m.blood": "1\n",
                "shared/list.go": "1\n2\n3\n",
            }  # fmt: skip
            for name, text in files.items():
                (root / name).parent.mkdir(parents=True, exist_ok=True)
                (root / name).write_text(text)
            self.assertEqual(code_lines(root / "a", ["go/*.go"]), 2)
            self.assertEqual(code_lines(root / "a", ["go/*.go", "go/x/*.go", "../shared/*.go"]), 5)
            self.assertEqual(code_lines(root / "a", ["b/*.blood"]), 1)
            with self.assertRaisesRegex(RuntimeError, "no source files"):
                code_lines(root / "a", ["missing/*.go"])


if __name__ == "__main__":
    unittest.main()
