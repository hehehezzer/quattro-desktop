from __future__ import annotations

import io
import json
import pathlib
import sys
import unittest
from contextlib import redirect_stdout
from unittest import mock

sys.path.insert(0, str(pathlib.Path(__file__).parents[1] / "src"))
import quattro_intelligence_panel as panel


class IntelligencePanelTests(unittest.TestCase):
    def test_semantic_unavailability_never_claims_hybrid(self):
        for value in (None, False, "true", 1):
            result = panel.semantic({"semantic": {"available": value, "backend": "local-neural"}})
            self.assertFalse(result["semanticAvailable"])
            self.assertEqual(result["retrievalMode"], "Lexical")
        self.assertEqual(panel.semantic({"semantic": {"available": True}})["retrievalMode"], "Hybrid")

    def test_cited_evidence_and_memory_keep_distinct_provenance(self):
        record = {"content": "durable evidence", "citation": {
            "path": "src/memory.py", "start_line": 12, "end_line": 24,
            "source_id": "code", "provenance": "current", "commit_sha": "abcdef"},
            "private_internal_metadata": {"owner": "not-display-safe"}}
        evidence = panel.evidence(record)
        self.assertEqual((evidence["path"], evidence["line"], evidence["endLine"]), ("src/memory.py", 12, 24))
        self.assertEqual(evidence["commit"], "abcdef")
        self.assertNotIn("not-display-safe", json.dumps(evidence))
        memory = panel.evidence({"content": "project fact", "verification": "disputed",
                                 "references": ["code:README.md:1-3"]}, True)
        self.assertEqual(memory["verification"], "disputed")
        self.assertEqual(memory["references"], ["code:README.md:1-3"])
        self.assertEqual(memory["path"], "")

    def test_unregistered_project_is_rejected_before_query(self):
        with mock.patch.object(panel, "call", return_value={"projects": ["quattro"]}) as call:
            with self.assertRaises(ValueError):
                panel.search(["core"], "/usr/bin", "unregistered", "knowledge", "memory")
        self.assertEqual(call.call_count, 1)

    def test_failure_does_not_serialize_private_exception(self):
        output = io.StringIO()
        with mock.patch.object(sys, "argv", ["panel", "status"]), \
             mock.patch.object(panel, "runtime", side_effect=ValueError("private-source-path")), \
             redirect_stdout(output):
            panel.main()
        value = json.loads(output.getvalue())
        self.assertEqual(value["status"], "unavailable")
        self.assertEqual(value["results"], [])
        self.assertNotIn("private-source-path", output.getvalue())


if __name__ == "__main__":
    unittest.main()
