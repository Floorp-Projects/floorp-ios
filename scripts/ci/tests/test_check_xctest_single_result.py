import contextlib
import copy
import importlib.util
import io
import json
import tempfile
import unittest
from pathlib import Path


SPEC = importlib.util.spec_from_file_location(
    "check_xctest_single_result",
    Path(__file__).parents[1] / "check-xctest-single-result.py",
)
checker = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(checker)

EXPECTED = (
    "ClientTests/FloorpNativeWebExtensionIntegrationTests/"
    "testBundledUBOLCatalogPackageIsVerifiedLoadsAndDeclaresDNRAndUI()"
)
CLASS_NAME = "FloorpNativeWebExtensionIntegrationTests"
METHOD_NAME = "testBundledUBOLCatalogPackageIsVerifiedLoadsAndDeclaresDNRAndUI()"


def case(children=None, result="Passed", identifier=None):
    node = {
        "name": METHOD_NAME,
        "nodeIdentifier": identifier or f"{CLASS_NAME}/{METHOD_NAME}",
        "nodeType": "Test Case",
        "result": result,
    }
    if children is not None:
        node["children"] = children
    return node


def report(test_case=None, bundle="ClientTests"):
    if test_case is None:
        test_case = case()
    return {
        "devices": [],
        "testPlanConfigurations": [],
        "testNodes": [{
            "name": "FloorpCI",
            "nodeType": "Test Plan",
            "result": "Passed",
            "children": [{
                "name": bundle,
                "nodeType": "Unit test bundle",
                "result": "Passed",
                "children": [{
                    "name": CLASS_NAME,
                    "nodeType": "Test Suite",
                    "result": "Passed",
                    "children": [test_case],
                }],
            }],
        }],
    }


def retry_children(first_result, second_result):
    return [
        {
            "name": "First Run",
            "nodeIdentifier": "1",
            "nodeType": "Repetition",
            "result": first_result,
        },
        {
            "name": "Retry 1",
            "nodeIdentifier": "2",
            "nodeType": "Repetition",
            "result": second_result,
        },
    ]


class XCTestSingleResultTests(unittest.TestCase):
    def assert_invalid(self, data, expected=EXPECTED):
        with self.assertRaises(checker.ValidationError):
            checker.validate_results(data, expected)

    def test_single_pass_and_failure_are_valid_results(self):
        self.assertEqual(checker.validate_results(report(case()), EXPECTED), "Passed")
        failed = case(children=[{
            "name": f"{CLASS_NAME}.swift:25: failed",
            "nodeType": "Failure Message",
        }], result="Failed")
        self.assertEqual(checker.validate_results(report(failed), EXPECTED), "Failed")

    def test_real_retry_shapes_are_ambiguous_and_rejected(self):
        for first, second in (
            ("Passed", "Passed"),
            ("Passed", "Failed"),
            ("Failed", "Passed"),
            ("Failed", "Failed"),
        ):
            with self.subTest(first=first, second=second):
                repeated = case(children=retry_children(first, second), result="Passed")
                self.assert_invalid(report(repeated))

    def test_nested_repetition_evidence_is_rejected(self):
        repeated = case(children=[{
            "name": "argument",
            "nodeType": "Arguments",
            "children": [{
                "name": "Repetition 1",
                "nodeType": "Repetition",
                "result": "Passed",
            }],
        }])
        self.assert_invalid(report(repeated))

    def test_missing_wrong_unexpected_duplicate_and_skipped_cases_are_rejected(self):
        self.assert_invalid(report(case(result="Skipped")))
        self.assert_invalid(report(case(result="Expected Failure")))
        self.assert_invalid(report(case(result="unknown")))

        data = report()
        data["testNodes"][0]["children"][0]["children"][0]["children"] = []
        self.assert_invalid(data)

        wrong = report(case(identifier=f"{CLASS_NAME}/testOther()"))
        self.assert_invalid(wrong)

        data = report()
        extra = case(identifier="OtherTests/testOther()")
        data["testNodes"][0]["children"][0]["children"][0]["children"].append(extra)
        self.assert_invalid(data)

        data = report()
        duplicate = copy.deepcopy(data["testNodes"][0]["children"][0]["children"][0]["children"][0])
        data["testNodes"][0]["children"][0]["children"][0]["children"].append(duplicate)
        self.assert_invalid(data)

    def test_malformed_results_and_identifiers_are_rejected(self):
        for data in (None, [], {}, {"testNodes": None}, {"testNodes": []}, {"testNodes": [None]}):
            with self.subTest(data=data):
                self.assert_invalid(data)
        for identifier in (None, "", "Suite/test()", "ClientTests/Suite/test()"):
            with self.subTest(identifier=identifier):
                broken = report()
                broken["testNodes"][0]["children"][0]["children"][0]["children"][0]["nodeIdentifier"] = identifier
                self.assert_invalid(broken)

    def run_cli(self, path, expected=EXPECTED):
        output, errors = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(output), contextlib.redirect_stderr(errors):
            status = checker.main(["--results", str(path), "--test", expected])
        return status, output.getvalue(), errors.getvalue()

    def test_cli_prints_exact_single_result_and_rejects_invalid_input(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "tests.json"
            path.write_text(json.dumps(report()), encoding="utf-8")
            status, output, errors = self.run_cli(path)
            self.assertEqual(status, 0)
            self.assertEqual(output, "Passed\n")
            self.assertEqual(errors, "")

            path.write_text(json.dumps(report(case(result="Failed"))), encoding="utf-8")
            status, output, errors = self.run_cli(path)
            self.assertEqual(status, 0)
            self.assertEqual(output, "Failed\n")
            self.assertEqual(errors, "")

            path.write_text("{broken", encoding="utf-8")
            status, output, errors = self.run_cli(path)
            self.assertEqual(status, 1)
            self.assertEqual(output, "")
            self.assertIn("Invalid single-attempt XCTest result", errors)


if __name__ == "__main__":
    unittest.main()
