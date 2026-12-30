import asyncio
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

import client_regressions as suite


class ReleaseChecks(unittest.IsolatedAsyncioTestCase):
    def check_report(self, rows, expected):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "report.json"
            summary = path.with_suffix(".md")
            self.assertEqual(suite.report(rows, path, summary), expected)
            self.assertEqual(json.loads(path.read_text()), rows)
            for row in rows:
                for field in ("app", "operation", "outcome", "version"):
                    self.assertIn(row[field], summary.read_text())

    @unittest.skipUnless(sys.platform == "darwin", "Swift SDK requires Darwin")
    async def test_release_contracts(self):
        rows = await suite.run("vtest")
        self.check_report(rows, 0)

    @unittest.skipUnless(sys.platform == "darwin", "Swift SDK requires Darwin")
    async def test_corrupt_replies(self):
        original = suite.Backend.infer
        for index, prompt in enumerate(("Name a harbor", "Hello", "lst")):
            async def corrupt(backend, model, context):
                if context["messages"][-1]["content"] == prompt:
                    return suite.InferenceOutput("wrong", 3, 2, 5, "runtime")
                return await original(backend, model, context)

            with self.subTest(prompt=prompt), patch.object(suite.Backend, "infer", corrupt):
                rows = await suite.run("vtest")
                expected = ["passed"] * 3
                expected[index] = "failed"
                self.assertEqual([row["outcome"] for row in rows], expected, rows)
                self.check_report(rows, 1)

    async def test_timeout_and_missing_do_not_hide_later_success(self):
        async def hang(path, row):
            row["operation"] = "blocked"
            await asyncio.Event().wait()

        rows = await suite.run("vtest", {"World Builder": hang, "zshart": suite.shell}, timeout=1)
        self.assertEqual([row["outcome"] for row in rows], ["timeout", "missing", "passed"])
        self.check_report(rows, 1)

    async def test_missing_alone_fails(self):
        rows = await suite.run("vtest", {"LLM Studio": suite.studio, "zshart": suite.shell})
        self.assertEqual([row["outcome"] for row in rows], ["missing", "passed", "passed"])
        self.check_report(rows, 1)
