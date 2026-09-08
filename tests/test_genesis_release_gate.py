import argparse
from contextlib import redirect_stderr, redirect_stdout
from io import StringIO
import json
from pathlib import Path
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import verify_enoch_descent as gate


class ReleaseGateTests(unittest.TestCase):
    def test_unittest_summary_retains_errors_and_skips(self):
        summary = gate._unittest_summary("Ran 857 tests in 38.378s\n\nFAILED (errors=1, skipped=7)\n")
        self.assertEqual(summary["tests_run"], 857)
        self.assertEqual(summary["errors"], 1)
        self.assertEqual(summary["skipped"], 7)
        self.assertEqual(summary["status"], "FAILED")

    def test_success_with_skips_is_not_reported_as_zero_skips(self):
        summary = gate._unittest_summary("Ran 857 tests in 1.0s\n\nOK (skipped=7)\n")
        self.assertEqual(summary["skipped"], 7)
        self.assertEqual(summary["status"], "OK")

    def test_non_unittest_output_has_unknown_counts(self):
        self.assertIsNone(gate._unittest_summary("custom validator succeeded"))

    def test_failure_report_survives_rejected_birth(self):
        with tempfile.TemporaryDirectory() as directory:
            report_path = Path(directory) / "report.json"

            def reject(args, report):
                self.assertEqual(args.generations, 2)
                report["validation_gates"].append({"depth": 2, "returncode": 1})
                raise gate.GenesisError("inherited dependency mismatch")

            with patch.object(gate, "run_gate", side_effect=reject), redirect_stderr(StringIO()):
                code = gate.main(["--report", str(report_path)])
            report = json.loads(report_path.read_text())
        self.assertEqual(code, 1)
        self.assertFalse(report["successful"])
        self.assertIn("dependency mismatch", report["error"])
        self.assertEqual(report["validation_gates"], [{"depth": 2, "returncode": 1}])

    def test_second_birth_uses_first_descendant_as_source(self):
        with tempfile.TemporaryDirectory() as directory:
            source = Path(directory)
            (source / "genesis.toml").write_text("schema_version = 1\n")
            revisions = {source: "a" * 40}
            calls = []

            def git(repo, *args):
                return "" if args[0] == "status" else revisions[repo]

            def inspect(**kwargs):
                package = kwargs["ancestor"]
                generation = {"enoch": 4, "noah": 5, "noahchild": 6}[package]
                return SimpleNamespace(root=source, package=package, generation=generation,
                                       commit_sha="a" * 40)

            def create(**kwargs):
                calls.append(kwargs)
                revision = ("b" if len(calls) == 1 else "c") * 40
                revisions[kwargs["repo"]] = revision
                return SimpleNamespace(repo=kwargs["repo"], package=kwargs["name"],
                                       name=kwargs["name"], parent_commit_sha=kwargs["source_ref"],
                                       birth_commit_sha=revision)

            args = argparse.Namespace(source=source, source_ref="a" * 40, name="noah",
                                      trust_source=False, generations=2)
            report = {"births": [], "validation_gates": []}
            with patch.object(gate, "_git", side_effect=git), \
                 patch.object(gate, "inspect_source", side_effect=inspect), \
                 patch.object(gate, "create_agent", side_effect=create), \
                 patch.object(gate, "_check_descendant"), \
                 patch.object(gate, "create_extension_package", return_value=SimpleNamespace(repo=source)), \
                 patch.object(gate, "_validate_extension_against_enoch", return_value={}), \
                 redirect_stdout(StringIO()):
                gate.run_gate(args, report)
        self.assertEqual(len(calls), 2)
        self.assertEqual(calls[1]["source"], calls[0]["repo"])
        self.assertEqual(calls[1]["source_ref"], "b" * 40)
        self.assertEqual(calls[1]["ancestor"], "noah")
        self.assertEqual([birth["depth"] for birth in report["births"]], [1, 2])
        self.assertTrue(report["successful"])


if __name__ == "__main__":
    unittest.main()
