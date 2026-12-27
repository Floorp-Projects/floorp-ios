import json
import os
from pathlib import Path
import re
import subprocess
import tempfile
import textwrap
import unittest


ROOT = Path(__file__).resolve().parents[3]


NATIVE_WEBEXTENSION_TEST_PREFIX = (
    "ClientTests/FloorpNativeWebExtensionIntegrationTests/"
)
HEAVY_NATIVE_WEBEXTENSION_TESTS = tuple(
    NATIVE_WEBEXTENSION_TEST_PREFIX + name
    for name in (
        "testBundledUBOLCatalogPackageIsVerifiedLoadsAndDeclaresDNRAndUI",
        "testBundledUBOLMatchedRulesRoutesThroughProductionHostInBothPrivacyRealms",
        "testBundledUBOLReconcilesSentinellessChangedContentScripts",
        "testBundledUBOLStorageRetryAndScriptConvergenceRecoverPartialFailures",
        "testClosingUBOLOptionsInvalidatesSameRealmNavigationReadiness",
        "testColdRestoreMigratesPreviousFloorpUBOLPackagesToTheCurrentBuild",
        "testMainMenuSelectsDarkReaderFromTwoActionPickerAndPresentsInteractivePopup",
        "testNavigationReadinessRejectsFocusChangeAfterEarlierCandidate",
        "testNavigationReadinessRetriesWhenUBOLOptionsInvalidateDuringLaterCandidate",
        "testNavigationReadinessRetriesWhenUBOLOptionsInvalidateDuringUBlockProbe",
        "testUBOLNavigationReadinessCachesOnlySuccessfulRealmProbes",
        "testUBOLReadinessRetriesTransientWebKitProbeFailuresWithFreshAttempts",
        "testUBOLReadinessRetriesUntilConcurrentTopologyChangesSettle",
        "testUBOLReenableWaitsForColdLaunchAfterDisable",
    )
)
HEAVY_NATIVE_WEBEXTENSION_ENV = "FLOORP_HEAVY_NATIVE_WEBEXTENSION_TESTS"


class FloorpCIPythonContractTests(unittest.TestCase):
    @staticmethod
    def _webkit_lifecycle_guard(workflow):
        guard_name = "      - name: Reject unsafe WebKit lifecycle diagnostics\n"
        guard = workflow.split(guard_name, 1)[1].split("\n      - name:", 1)[0]
        return guard_name, guard

    @staticmethod
    def _webkit_lifecycle_guard_script(guard):
        run_marker = "        run: |\n"
        return textwrap.dedent(guard.split(run_marker, 1)[1])

    @staticmethod
    def _step(workflow, name):
        marker = f"      - name: {name}\n"
        remainder = workflow.split(marker, 1)[1]
        boundary = re.search(r"\n(?=      - name:|  [A-Za-z0-9_-]+:)", remainder)
        return remainder[: boundary.start()] if boundary else remainder

    @staticmethod
    def _step_script(step):
        return textwrap.dedent(step.split("        run: |\n", 1)[1])

    @staticmethod
    def _heavy_selectors(workflow):
        marker = f"  {HEAVY_NATIVE_WEBEXTENSION_ENV}: |"
        lines = workflow.splitlines()
        start = lines.index(marker)
        selectors = []
        for line in lines[start + 1:]:
            if line.startswith("    ") and line.strip():
                selectors.append(line.strip())
                continue
            break
        return selectors

    def test_primary_ci_runs_release_contract_suites(self):
        workflow = (ROOT / ".github/workflows/ci.yml").read_text()
        self.assertIn("name: Run Floorp release contract tests", workflow)
        self.assertIn(
            "python3 -m unittest discover -s scripts/ci/tests -p 'test_*.py'",
            workflow,
        )
        self.assertIn(
            "python3 -m unittest discover -s scripts/staging/tests -p 'test_*.py'",
            workflow,
        )

    def test_ubol_production_host_integration_runs_in_an_isolated_process(self):
        workflow = (ROOT / ".github/workflows/ci.yml").read_text()
        test_identifier = (
            "ClientTests/FloorpNativeWebExtensionIntegrationTests/"
            "testBundledUBOLBlocksProductionHostTabsAndRendersDashboard"
        )
        unit_step = workflow.split("      - name: Run unit tests\n", 1)[1].split(
            "\n      - name:", 1
        )[0]
        isolated_step = workflow.split(
            "      - name: Run uBlock Origin Lite production-host integration\n", 1
        )[1].split("\n      - name:", 1)[0]
        acceptance = workflow.index(
            "      - name: Run uBlock Origin Lite release acceptance\n"
        )
        isolated = workflow.index(
            "      - name: Run uBlock Origin Lite production-host integration\n"
        )

        self.assertIn(f"-skip-testing:{test_identifier}", unit_step)
        self.assertIn(f"-only-testing:{test_identifier}", isolated_step)
        self.assertIn("FloorpUBOLProductionHost.xcresult", isolated_step)
        self.assertIn("timeout-minutes: 15", isolated_step)
        self.assertIn("-default-test-execution-time-allowance 720", isolated_step)
        self.assertIn("-maximum-test-execution-time-allowance 720", isolated_step)
        self.assertIn(
            "testBundledUBOLBlocksProductionHostTabsAndRendersDashboard]' passed",
            isolated_step,
        )
        self.assertLess(isolated, acceptance)

    def test_heavy_native_webextension_cold_tests_have_a_single_source_of_truth(self):
        workflow = (ROOT / ".github/workflows/ci.yml").read_text()
        selectors = self._heavy_selectors(workflow)
        production_host_test = (
            NATIVE_WEBEXTENSION_TEST_PREFIX
            + "testBundledUBOLBlocksProductionHostTabsAndRendersDashboard"
        )
        source = (
            ROOT
            / "firefox-ios/firefox-ios-tests/Tests/ClientTests/Coordinators/"
            "FloorpNativeWebExtensionIntegrationTests.swift"
        ).read_text()
        plan = json.loads(
            (ROOT / "firefox-ios/firefox-ios-tests/Tests/FloorpCI.xctestplan").read_text()
        )
        selected = {
            test
            for target in plan["testTargets"]
            if target["target"]["name"] == "ClientTests"
            for test in target.get("selectedTests", [])
        }

        primary_scope = workflow.split("\n  webextension-os-matrix:\n", 1)[0]
        self.assertEqual(workflow.count(f"  {HEAVY_NATIVE_WEBEXTENSION_ENV}: |"), 1)
        self.assertEqual(selectors, list(HEAVY_NATIVE_WEBEXTENSION_TESTS))
        self.assertEqual(len(selectors), len(set(selectors)))
        self.assertNotIn(production_host_test, selectors)
        for selector in selectors:
            method = selector.rsplit("/", 1)[1]
            self.assertEqual(
                primary_scope.count(selector),
                1,
                f"{selector} must only appear in the shared selector list",
            )
            self.assertRegex(source, rf"func\s+{re.escape(method)}\s*\(\)")
            self.assertIn(
                f"FloorpNativeWebExtensionIntegrationTests/{method}()",
                selected,
            )

    def test_heavy_native_webextension_selector_validation_fails_closed(self):
        workflow = (ROOT / ".github/workflows/ci.yml").read_text()
        step = self._step(workflow, "Validate heavy native WebExtension cold test selectors")
        script = self._step_script(step)
        source_relative = Path(
            "firefox-ios/firefox-ios-tests/Tests/ClientTests/Coordinators/"
            "FloorpNativeWebExtensionIntegrationTests.swift"
        )
        plan_relative = Path("firefox-ios/firefox-ios-tests/Tests/FloorpCI.xctestplan")
        selector_text = "\n".join(HEAVY_NATIVE_WEBEXTENSION_TESTS) + "\n"

        def copy_inputs(directory):
            for relative in (source_relative, plan_relative):
                destination = directory / relative
                destination.parent.mkdir(parents=True, exist_ok=True)
                destination.write_text((ROOT / relative).read_text())

        def run_validation(directory, selectors=selector_text):
            environment = os.environ.copy()
            environment[HEAVY_NATIVE_WEBEXTENSION_ENV] = selectors
            environment["RUNNER_TEMP"] = str(directory)
            return subprocess.run(
                ["bash", "-c", script],
                cwd=directory,
                env=environment,
                check=False,
                capture_output=True,
                text=True,
            )

        syntax = subprocess.run(
            ["bash", "-n", "-c", script], capture_output=True, text=True, check=False
        )
        self.assertEqual(syntax.returncode, 0, syntax.stderr)

        with tempfile.TemporaryDirectory() as temporary:
            directory = Path(temporary)
            copy_inputs(directory)
            result = run_validation(directory)
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            self.assertIn(f"Validated {len(HEAVY_NATIVE_WEBEXTENSION_TESTS)}", result.stdout)

        with tempfile.TemporaryDirectory() as temporary:
            directory = Path(temporary)
            copy_inputs(directory)
            result = run_validation(directory, selectors="")
            self.assertNotEqual(result.returncode, 0)
            self.assertIn("empty", result.stdout + result.stderr)

        with tempfile.TemporaryDirectory() as temporary:
            directory = Path(temporary)
            copy_inputs(directory)
            duplicated = selector_text + HEAVY_NATIVE_WEBEXTENSION_TESTS[0] + "\n"
            result = run_validation(directory, selectors=duplicated)
            self.assertNotEqual(result.returncode, 0)
            self.assertIn("duplicate", result.stdout + result.stderr)

        first_method = HEAVY_NATIVE_WEBEXTENSION_TESTS[0].rsplit("/", 1)[1]
        with tempfile.TemporaryDirectory() as temporary:
            directory = Path(temporary)
            copy_inputs(directory)
            source_path = directory / source_relative
            source_path.write_text(
                source_path.read_text().replace(
                    f"func {first_method}()", f"func {first_method}Renamed()", 1
                )
            )
            result = run_validation(directory)
            self.assertNotEqual(result.returncode, 0)
            self.assertIn("missing from", result.stdout + result.stderr)

        with tempfile.TemporaryDirectory() as temporary:
            directory = Path(temporary)
            copy_inputs(directory)
            plan_path = directory / plan_relative
            plan_path.write_text(
                plan_path.read_text().replace(first_method, "RenamedSelector", 1)
            )
            result = run_validation(directory)
            self.assertNotEqual(result.returncode, 0)
            self.assertIn("FloorpCI.xctestplan", result.stdout + result.stderr)

        with tempfile.TemporaryDirectory() as temporary:
            directory = Path(temporary)
            copy_inputs(directory)
            plan_path = directory / plan_relative
            selected_entry = f"FloorpNativeWebExtensionIntegrationTests/{first_method}()"
            plan_lines = plan_path.read_text().splitlines()
            selected_index = next(
                index for index, line in enumerate(plan_lines) if selected_entry in line
            )
            plan_lines.insert(selected_index + 1, plan_lines[selected_index])
            plan_path.write_text("\n".join(plan_lines) + "\n")
            result = run_validation(directory)
            self.assertNotEqual(result.returncode, 0)
            self.assertIn("exactly once", result.stdout + result.stderr)

    def test_heavy_native_webextension_cold_lane_preserves_the_broad_contract(self):
        workflow = (ROOT / ".github/workflows/ci.yml").read_text()
        build_job = workflow.split("  build-and-test:\n", 1)[1].split(
            "\n  webextension-os-matrix:\n", 1
        )[0]
        unit_step = self._step(workflow, "Run unit tests")
        cold_step = self._step(workflow, "Run heavy native WebExtension cold tests")
        upload_step = self._step(workflow, "Upload heavy native WebExtension cold-test result")
        production_step = self._step(
            workflow, "Run uBlock Origin Lite production-host integration"
        )
        diagnostics_step = self._step(workflow, "Upload diagnostics")
        production_host_test = (
            NATIVE_WEBEXTENSION_TEST_PREFIX
            + "testBundledUBOLBlocksProductionHostTabsAndRendersDashboard"
        )

        self.assertLess(
            workflow.index("      - name: Run unit tests\n"),
            workflow.index("      - name: Run heavy native WebExtension cold tests\n"),
        )
        self.assertLess(
            workflow.index("      - name: Run heavy native WebExtension cold tests\n"),
            workflow.index("      - name: Run uBlock Origin Lite production-host integration\n"),
        )
        self.assertIn("timeout-minutes: 90", unit_step)
        self.assertIn("-default-test-execution-time-allowance 120", unit_step)
        self.assertIn("-maximum-test-execution-time-allowance 240", unit_step)
        self.assertIn("-retry-tests-on-failure", unit_step)
        self.assertIn("-test-iterations 2", unit_step)
        self.assertIn("-test-repetition-relaunch-enabled YES", unit_step)
        self.assertIn('"${heavy_skip_arguments[@]}"', unit_step)
        self.assertIn(f"-skip-testing:{production_host_test}", unit_step)
        for selector in HEAVY_NATIVE_WEBEXTENSION_TESTS:
            self.assertNotIn(selector, unit_step)

        self.assertRegex(build_job, r"(?m)^    runs-on: macos-26-intel$")
        self.assertRegex(build_job, r"(?m)^    timeout-minutes: 360$")
        self.assertIn("timeout-minutes: 120", cold_step)
        self.assertEqual(cold_step.count("-only-testing:"), 1)
        self.assertIn('-only-testing:"$heavy_test"', cold_step)
        self.assertIn("-parallel-testing-enabled NO", cold_step)
        self.assertIn("-default-test-execution-time-allowance 720", cold_step)
        self.assertIn("-maximum-test-execution-time-allowance 720", cold_step)
        self.assertNotIn("-retry-tests-on-failure", cold_step)
        self.assertNotIn("-test-iterations 2", cold_step)
        self.assertNotIn("-test-repetition-relaunch-enabled YES", cold_step)
        self.assertIn(
            "FloorpNativeWebExtensionCold-${test_method}-attempt-${attempt}.xcresult",
            cold_step,
        )
        self.assertIn(
            "native-webextension-cold-${test_method}-attempt-${attempt}.log", cold_step
        )
        self.assertIn(
            "native-webextension-cold-${test_method}-attempt-${attempt}-tests.json",
            cold_step,
        )
        self.assertIn(
            'validated_result_root="$RUNNER_TEMP/FloorpNativeWebExtensionColdValidated"',
            cold_step,
        )
        self.assertIn('mkdir -p "$validated_result_root"', cold_step)
        self.assertIn('mv "$result_path" "$validated_result_path"', cold_step)
        self.assertIn("check-xctest-single-result.py", cold_step)
        self.assertIn('--test "${heavy_test}()"', cold_step)
        self.assertIn('retry_selectors+=("$heavy_test")', cold_step)
        self.assertIn('run_heavy_attempt "$retry_test" "2"', cold_step)
        self.assertIn("failed both its initial attempt and isolated retry", cold_step)
        self.assertIn('exit "$first_unrecovered_xcodebuild_status"', cold_step)
        self.assertIn("Fatal error: No definition registered for type:", cold_step)
        self.assertNotIn('"${heavy_only_arguments[@]}"', cold_step)
        self.assertNotIn("FloorpNativeWebExtensionCold.xcresult", cold_step)
        self.assertNotIn("native-webextension-cold.log", cold_step)
        self.assertNotIn(production_host_test, cold_step)
        for selector in HEAVY_NATIVE_WEBEXTENSION_TESTS:
            self.assertNotIn(selector, cold_step)

        self.assertIn("if: always()", upload_step)
        self.assertIn("floorp-native-webextension-cold-${{ github.run_id }}", upload_step)
        self.assertIn(
            "${{ runner.temp }}/FloorpNativeWebExtensionColdValidated/*.xcresult",
            upload_step,
        )
        self.assertNotIn(
            "${{ runner.temp }}/FloorpNativeWebExtensionCold-*.xcresult", upload_step
        )
        self.assertIn("${{ runner.temp }}/native-webextension-cold-*.log", upload_step)
        self.assertIn("${{ runner.temp }}/native-webextension-cold-*-tests.json", upload_step)
        self.assertIn(
            "${{ runner.temp }}/FloorpNativeWebExtensionColdValidated/*.xcresult",
            diagnostics_step,
        )
        self.assertNotIn(
            "${{ runner.temp }}/FloorpNativeWebExtensionCold-*.xcresult", diagnostics_step
        )
        self.assertIn("${{ runner.temp }}/native-webextension-cold-*.log", diagnostics_step)
        self.assertIn("${{ runner.temp }}/native-webextension-cold-*-tests.json", diagnostics_step)
        self.assertIn(f"-only-testing:{production_host_test}", production_step)

    def test_broad_unit_shell_wiring_skips_exactly_the_heavy_selectors(self):
        workflow = (ROOT / ".github/workflows/ci.yml").read_text()
        step = self._step(workflow, "Run unit tests")
        script = self._step_script(step)
        selector_text = "\n".join(HEAVY_NATIVE_WEBEXTENSION_TESTS) + "\n"
        production_host_test = (
            NATIVE_WEBEXTENSION_TEST_PREFIX
            + "testBundledUBOLBlocksProductionHostTabsAndRendersDashboard"
        )

        with tempfile.TemporaryDirectory() as temporary:
            directory = Path(temporary)
            binary = directory / "bin"
            binary.mkdir()
            xcodebuild = binary / "xcodebuild"
            xcodebuild.write_text(
                '#!/bin/sh\nprintf "%s\\n" "$@" > "$RUNNER_TEMP/unit-arguments.txt"\n'
            )
            xcodebuild.chmod(0o755)
            environment = dict(
                os.environ,
                RUNNER_TEMP=str(directory),
                PROJECT_PATH="project",
                SCHEME="Fennec",
                CONFIGURATION="Fennec_Testing",
                DESTINATION="simulator",
            )
            environment[HEAVY_NATIVE_WEBEXTENSION_ENV] = selector_text
            environment["PATH"] = f"{binary}{os.pathsep}{environment['PATH']}"
            process = subprocess.run(
                ["bash", "-c", script],
                cwd=ROOT,
                env=environment,
                capture_output=True,
                text=True,
                check=False,
            )

            self.assertEqual(process.returncode, 0, process.stdout + process.stderr)
            arguments = (directory / "unit-arguments.txt").read_text().splitlines()
            skip_arguments = [
                argument for argument in arguments if argument.startswith("-skip-testing:")
            ]
            self.assertEqual(
                skip_arguments,
                [f"-skip-testing:{selector}" for selector in HEAVY_NATIVE_WEBEXTENSION_TESTS]
                + [f"-skip-testing:{production_host_test}"],
            )
            self.assertIn("-retry-tests-on-failure", arguments)
            self.assertIn("120", arguments)
            self.assertIn("240", arguments)

    def test_heavy_native_webextension_cold_lane_shell_wiring_fails_closed(self):
        workflow = (ROOT / ".github/workflows/ci.yml").read_text()
        step = self._step(workflow, "Run heavy native WebExtension cold tests")
        script = self._step_script(step)
        selector_text = "\n".join(HEAVY_NATIVE_WEBEXTENSION_TESTS) + "\n"

        def write_fake_xcodebuild(path):
            path.write_text(
                """#!/usr/bin/env python3
import json
import os
import sys

arguments = sys.argv[1:]
selector = next(
    (argument.split(':', 1)[1] for argument in arguments if argument.startswith('-only-testing:')),
    '',
)
result_path = ''
if '-resultBundlePath' in arguments:
    result_path = arguments[arguments.index('-resultBundlePath') + 1]
method = ''
attempt = ''
name = os.path.basename(result_path)
prefix = 'FloorpNativeWebExtensionCold-'
suffix = '.xcresult'
if name.startswith(prefix) and name.endswith(suffix):
    stem = name[len(prefix):-len(suffix)]
    method, separator, attempt = stem.rpartition('-attempt-')
    if separator != '-attempt-' or attempt not in {'1', '2'}:
        method = ''
        attempt = ''
record_path = os.path.join(os.environ['RUNNER_TEMP'], 'heavy-invocations.jsonl')
with open(record_path, 'a', encoding='utf-8') as record:
    record.write(json.dumps({
        'arguments': arguments,
        'selector': selector,
        'resultPath': result_path,
        'method': method,
        'attempt': attempt,
    }) + '\\n')
if os.environ.get('FLOORP_XCODEBUILD_MODE') != 'missing-result' and result_path:
    os.makedirs(result_path, exist_ok=True)
output = os.environ.get('FLOORP_TEST_OUTPUT', '')
if output:
    print(output, end='')
statuses = json.loads(os.environ.get('FLOORP_XCODEBUILD_STATUSES', '{}'))
status = int(statuses.get(f'{method}:{attempt}', statuses.get('*', 0)))
sys.exit(status)
"""
            )

        def write_fake_xcrun(path):
            path.write_text(
                """#!/usr/bin/env python3
import json
import os
import sys

arguments = sys.argv[1:]
result_path = arguments[arguments.index('--path') + 1]
name = os.path.basename(result_path)
prefix = 'FloorpNativeWebExtensionCold-'
suffix = '.xcresult'
stem = name[len(prefix):-len(suffix)]
method, _, attempt = stem.rpartition('-attempt-')
results = json.loads(os.environ.get('FLOORP_XCRUN_RESULTS', '{}'))
mode = results.get(f'{method}:{attempt}', results.get('*', 'passed'))
if mode == 'export-fail':
    sys.exit(4)
if mode == 'malformed':
    print('{broken')
    sys.exit(0)
identifier = 'FloorpNativeWebExtensionIntegrationTests/' + method + '()'
if mode == 'wrong':
    identifier = 'FloorpNativeWebExtensionIntegrationTests/testWrongEvidence()'
result = {
    'passed': 'Passed',
    'failed': 'Failed',
    'skipped': 'Skipped',
    'repeated': 'Passed',
}.get(mode, 'Passed')
case = {
    'nodeType': 'Test Case',
    'nodeIdentifier': identifier,
    'result': result,
}
if mode == 'repeated':
    case['children'] = [
        {
            'nodeType': 'Repetition',
            'name': 'First Run',
            'nodeIdentifier': '1',
            'result': 'Passed',
        },
        {
            'nodeType': 'Repetition',
            'name': 'Retry 1',
            'nodeIdentifier': '2',
            'result': 'Passed',
        },
    ]
cases = [] if mode == 'missing' else [case]
report = {'testNodes': [{
    'nodeType': 'Test Plan',
    'children': [{
        'nodeType': 'Unit test bundle',
        'name': 'ClientTests',
        'children': [{'nodeType': 'Test Suite', 'children': cases}],
    }],
}]}
print(json.dumps(report))
"""
            )

        def run_lane(
            xcodebuild_statuses=None,
            xcresult_results=None,
            output="",
            selectors=selector_text,
            xcodebuild_mode="pass",
            broken_tee=False,
        ):
            with tempfile.TemporaryDirectory() as temporary:
                directory = Path(temporary)
                binary = directory / "bin"
                binary.mkdir()
                xcodebuild = binary / "xcodebuild"
                write_fake_xcodebuild(xcodebuild)
                xcodebuild.chmod(0o755)
                xcrun = binary / "xcrun"
                write_fake_xcrun(xcrun)
                xcrun.chmod(0o755)
                if broken_tee:
                    tee = binary / "tee"
                    if broken_tee == "silent":
                        tee.write_text("#!/bin/sh\ncat >/dev/null\n")
                    else:
                        tee.write_text("#!/bin/sh\nexit 3\n")
                    tee.chmod(0o755)
                environment = dict(
                    os.environ,
                    RUNNER_TEMP=str(directory),
                    PROJECT_PATH="project",
                    SCHEME="Fennec",
                    CONFIGURATION="Fennec_Testing",
                    DESTINATION="simulator",
                    FLOORP_TEST_OUTPUT=output,
                    FLOORP_XCODEBUILD_STATUSES=json.dumps(xcodebuild_statuses or {}),
                    FLOORP_XCRUN_RESULTS=json.dumps(xcresult_results or {}),
                    FLOORP_XCODEBUILD_MODE=xcodebuild_mode,
                )
                environment[HEAVY_NATIVE_WEBEXTENSION_ENV] = selectors
                environment["PATH"] = f"{binary}{os.pathsep}{environment['PATH']}"
                process = subprocess.run(
                    ["bash", "-c", script],
                    cwd=ROOT,
                    env=environment,
                    capture_output=True,
                    text=True,
                    check=False,
                )
                record_path = directory / "heavy-invocations.jsonl"
                invocations = []
                if record_path.exists():
                    invocations = [
                        json.loads(line)
                        for line in record_path.read_text().splitlines()
                        if line.strip()
                    ]
                artifacts = sorted(
                    str(path.relative_to(directory)) for path in directory.rglob("*")
                )
                return process, invocations, artifacts

        syntax = subprocess.run(
            ["bash", "-n", "-c", script], capture_output=True, text=True, check=False
        )
        self.assertEqual(syntax.returncode, 0, syntax.stderr)

        process, invocations, artifacts = run_lane()
        self.assertEqual(process.returncode, 0, process.stdout + process.stderr)
        self.assertEqual(
            [invocation["selector"] for invocation in invocations],
            list(HEAVY_NATIVE_WEBEXTENSION_TESTS),
        )
        self.assertEqual(
            [invocation["attempt"] for invocation in invocations],
            ["1"] * len(HEAVY_NATIVE_WEBEXTENSION_TESTS),
        )
        result_paths = []
        for invocation, selector in zip(invocations, HEAVY_NATIVE_WEBEXTENSION_TESTS):
            arguments = invocation["arguments"]
            only_arguments = [
                argument for argument in arguments if argument.startswith("-only-testing:")
            ]
            self.assertEqual(only_arguments, [f"-only-testing:{selector}"])
            self.assertNotIn("-retry-tests-on-failure", arguments)
            self.assertNotIn("-test-iterations", arguments)
            self.assertNotIn("-test-repetition-relaunch-enabled", arguments)
            self.assertIn("720", arguments)
            result_paths.append(invocation["resultPath"])
        self.assertEqual(len(result_paths), len(set(result_paths)))
        validated_root = "FloorpNativeWebExtensionColdValidated"
        self.assertIn(validated_root, artifacts)
        for selector in HEAVY_NATIVE_WEBEXTENSION_TESTS:
            method = selector.rsplit("/", 1)[1]
            result_name = f"FloorpNativeWebExtensionCold-{method}-attempt-1.xcresult"
            self.assertIn(f"{validated_root}/{result_name}", artifacts)
            self.assertNotIn(result_name, artifacts)
            self.assertIn(f"native-webextension-cold-{method}-attempt-1.log", artifacts)
            self.assertIn(f"native-webextension-cold-{method}-attempt-1-tests.json", artifacts)
            self.assertNotIn(
                f"{validated_root}/FloorpNativeWebExtensionCold-{method}-attempt-2.xcresult",
                artifacts,
            )

        first_selector = HEAVY_NATIVE_WEBEXTENSION_TESTS[0]
        first_method = first_selector.rsplit("/", 1)[1]
        first_key = f"{first_method}:1"
        retry_key = f"{first_method}:2"

        process, invocations, artifacts = run_lane(
            xcodebuild_statuses={first_key: 65},
            xcresult_results={first_key: "failed"},
        )
        self.assertEqual(process.returncode, 0, process.stdout + process.stderr)
        self.assertEqual(len(invocations), len(HEAVY_NATIVE_WEBEXTENSION_TESTS) + 1)
        self.assertEqual(
            [invocation["selector"] for invocation in invocations[:len(HEAVY_NATIVE_WEBEXTENSION_TESTS)]],
            list(HEAVY_NATIVE_WEBEXTENSION_TESTS),
        )
        self.assertEqual(
            [invocation["attempt"] for invocation in invocations[:len(HEAVY_NATIVE_WEBEXTENSION_TESTS)]],
            ["1"] * len(HEAVY_NATIVE_WEBEXTENSION_TESTS),
        )
        retry_invocations = invocations[len(HEAVY_NATIVE_WEBEXTENSION_TESTS):]
        self.assertEqual(len(retry_invocations), 1)
        self.assertEqual(retry_invocations[0]["selector"], first_selector)
        self.assertEqual(retry_invocations[0]["attempt"], "2")
        self.assertIn(f"native-webextension-cold-{first_method}-attempt-1.log", artifacts)
        self.assertIn(f"native-webextension-cold-{first_method}-attempt-2.log", artifacts)
        self.assertIn(
            f"{validated_root}/FloorpNativeWebExtensionCold-{first_method}-attempt-1.xcresult",
            artifacts,
        )
        self.assertIn(
            f"{validated_root}/FloorpNativeWebExtensionCold-{first_method}-attempt-2.xcresult",
            artifacts,
        )

        process, invocations, artifacts = run_lane(
            xcodebuild_statuses={first_key: 65, retry_key: 65},
            xcresult_results={first_key: "failed", retry_key: "failed"},
        )
        self.assertEqual(process.returncode, 65, process.stdout + process.stderr)
        self.assertEqual(len(invocations), len(HEAVY_NATIVE_WEBEXTENSION_TESTS) + 1)
        self.assertIn("failed both its initial attempt and isolated retry", process.stdout)
        self.assertIn(
            f"{validated_root}/FloorpNativeWebExtensionCold-{first_method}-attempt-1.xcresult",
            artifacts,
        )
        self.assertIn(
            f"{validated_root}/FloorpNativeWebExtensionCold-{first_method}-attempt-2.xcresult",
            artifacts,
        )

        process, invocations, artifacts = run_lane(xcresult_results={first_key: "failed"})
        self.assertEqual(process.returncode, 1, process.stdout + process.stderr)
        self.assertEqual(len(invocations), len(HEAVY_NATIVE_WEBEXTENSION_TESTS))
        self.assertIn("not consistent single-attempt evidence", process.stdout)
        self.assertNotIn(
            f"{validated_root}/FloorpNativeWebExtensionCold-{first_method}-attempt-1.xcresult",
            artifacts,
        )
        second_method = HEAVY_NATIVE_WEBEXTENSION_TESTS[1].rsplit("/", 1)[1]
        self.assertIn(
            f"{validated_root}/FloorpNativeWebExtensionCold-{second_method}-attempt-1.xcresult",
            artifacts,
        )

        process, invocations, _ = run_lane(
            xcodebuild_statuses={first_key: 65},
            xcresult_results={first_key: "failed", retry_key: "repeated"},
        )
        self.assertEqual(process.returncode, 1, process.stdout + process.stderr)
        self.assertEqual(len(invocations), len(HEAVY_NATIVE_WEBEXTENSION_TESTS) + 1)
        self.assertIn("ambiguous repeated-attempt evidence", process.stderr)

        process, invocations, _ = run_lane(
            xcodebuild_statuses={first_key: 65, retry_key: 70},
            xcresult_results={first_key: "failed"},
        )
        self.assertEqual(process.returncode, 70, process.stdout + process.stderr)
        self.assertEqual(len(invocations), len(HEAVY_NATIVE_WEBEXTENSION_TESTS) + 1)
        self.assertIn("not consistent single-attempt evidence", process.stdout)

        for nonzero_status in (65, 70):
            with self.subTest(passed_evidence_status=nonzero_status):
                process, invocations, _ = run_lane(
                    xcodebuild_statuses={first_key: nonzero_status}
                )
                self.assertEqual(
                    process.returncode,
                    nonzero_status,
                    process.stdout + process.stderr,
                )
                self.assertEqual(len(invocations), len(HEAVY_NATIVE_WEBEXTENSION_TESTS))
                self.assertIn("not consistent single-attempt evidence", process.stdout)

        evidence_cases = (
            ("missing", "missing test case"),
            ("skipped", "no single Passed or Failed result"),
            ("wrong", "unexpected test cases"),
            ("repeated", "ambiguous repeated-attempt evidence"),
            ("malformed", "Invalid single-attempt XCTest result"),
        )
        for mode, message in evidence_cases:
            with self.subTest(mode=mode):
                process, invocations, _ = run_lane(xcresult_results={first_key: mode})
                self.assertNotEqual(process.returncode, 0)
                self.assertEqual(len(invocations), len(HEAVY_NATIVE_WEBEXTENSION_TESTS))
                self.assertIn(message, process.stderr)

        process, invocations, _ = run_lane(selectors="")
        self.assertNotEqual(process.returncode, 0)
        self.assertIn("empty", process.stdout + process.stderr)
        self.assertEqual(invocations, [])

        process, invocations, _ = run_lane(
            output="Fatal error: No definition registered for type: Service\n"
        )
        self.assertNotEqual(process.returncode, 0)
        self.assertEqual(len(invocations), len(HEAVY_NATIVE_WEBEXTENSION_TESTS))
        self.assertIn("host resolved an AppContainer dependency", process.stdout)

        process, invocations, _ = run_lane(xcodebuild_mode="missing-result")
        self.assertNotEqual(process.returncode, 0)
        self.assertEqual(len(invocations), len(HEAVY_NATIVE_WEBEXTENSION_TESTS))
        self.assertIn("did not produce a result bundle", process.stdout)

        process, invocations, _ = run_lane(
            xcodebuild_mode="missing-result", xcodebuild_statuses={"*": 65}
        )
        self.assertEqual(process.returncode, 65, process.stdout + process.stderr)
        self.assertEqual(len(invocations), len(HEAVY_NATIVE_WEBEXTENSION_TESTS))
        self.assertIn("did not produce a result bundle", process.stdout)

        process, invocations, _ = run_lane(xcresult_results={"*": "export-fail"})
        self.assertNotEqual(process.returncode, 0)
        self.assertEqual(len(invocations), len(HEAVY_NATIVE_WEBEXTENSION_TESTS))
        self.assertIn("could not be exported", process.stdout)

        process, invocations, _ = run_lane(broken_tee=True)
        self.assertNotEqual(process.returncode, 0)
        self.assertEqual(len(invocations), len(HEAVY_NATIVE_WEBEXTENSION_TESTS))
        self.assertIn("log capture exited", process.stdout)

        process, invocations, _ = run_lane(broken_tee="silent")
        self.assertNotEqual(process.returncode, 0)
        self.assertEqual(len(invocations), len(HEAVY_NATIVE_WEBEXTENSION_TESTS))
        self.assertIn("did not produce a log", process.stdout)

    def test_primary_ci_centrally_rejects_unsafe_webkit_lifecycle_diagnostics(self):
        workflow = (ROOT / ".github/workflows/ci.yml").read_text()
        guard_name, guard = self._webkit_lifecycle_guard(workflow)
        signatures = (
            "Completion handler for function call is no longer reachable",
            "InvalidTransition",
        )
        logs = (
            '$RUNNER_TEMP/webview-observer-stability.log',
            '$RUNNER_TEMP/test.log',
            '$RUNNER_TEMP/ubol-production-host.log',
            '$RUNNER_TEMP/ubol-release-acceptance.log',
        )

        self.assertIn("if: always()", guard)
        self.assertNotIn("continue-on-error:", guard)
        for signature in signatures:
            self.assertIn(signature, guard)
            self.assertEqual(workflow.count(signature), 1)
        for log in logs:
            self.assertIn(log, guard)
            self.assertEqual(guard.count(log), 1)
        self.assertIn(
            'for log_path in "$RUNNER_TEMP"/native-webextension-cold-*.log; do', guard
        )
        self.assertIn('check_webkit_lifecycle_log "$log_path"', guard)
        self.assertIn('[[ -f "$log" ]] || return 0', guard)
        self.assertIn('if [[ "$grep_status" -ne 1 ]]', guard)
        self.assertIn("violations=1", guard)
        self.assertIn('exit "$violations"', guard)
        for producer in (
            "      - name: Run unit tests\n",
            "      - name: Run uBlock Origin Lite production-host integration\n",
            "      - name: Run uBlock Origin Lite release acceptance\n",
        ):
            self.assertLess(workflow.index(producer), workflow.index(guard_name))

    def test_ubol_acceptance_uses_one_owned_page_per_readiness_lifecycle(self):
        source = (
            ROOT
            / "firefox-ios/firefox-ios-tests/Tests/ClientTests/Coordinators/"
            "FloorpUBOLWebKitDiagnosticsTests.swift"
        ).read_text()
        host_source = (
            ROOT
            / "firefox-ios/Floorp/NativeWebExtensions/"
            "FloorpNativeWebExtensionHost.swift"
        ).read_text()
        session = source.split(
            "private final class FloorpUBOLReleaseAcceptanceSession {\n", 1
        )[1].split("\nprivate enum FloorpUBOLDNRDiagnosticError", 1)[0]
        run = session.split(
            "    func run() async throws -> FloorpUBOLReleaseAcceptanceReport {\n", 1
        )[1].split("\n    private func inspectActionPopup", 1)[0]
        initial_readiness = session.split(
            "    private func prepareInitialExtensionPage() async throws {\n", 1
        )[1].split("\n    private func inspectActionPopup", 1)[0].split(
            '        print("FLOORP_UBOL_RELEASE_GATE context-loaded")\n', 1
        )[1]
        warm_readiness = session.split(
            "    private func verifyBackgroundWakePreservesState() async throws\n", 1
        )[1].split("\n    private static func makeContext", 1)[0]
        page_factory = session.split(
            "    private static func makeExtensionPage(\n", 1
        )[1].split("\n    private static func waitUntilBackgroundIsReady", 1)[0]
        navigation_waiter = source.split(
            "private final class FloorpUBOLNavigationWaiter: NSObject, WKNavigationDelegate {\n",
            1,
        )[1].split("\n@MainActor\nprivate final class FloorpUBOLDiagnosticControllerDelegate", 1)[0]

        self.assertNotIn("makeReadyExtensionPage", session)
        self.assertNotIn("extension-page-attempt", session)
        self.assertEqual(page_factory.count("WKWebView(frame:"), 1)
        self.assertNotIn("for attempt in", page_factory)
        self.assertNotIn("floorpTearDownDiagnosticWebViewIfSafe", page_factory)

        lifecycle_tokens = (
            "makeExtensionPage(context: context)",
            "retainedExtensionWebView = readyPage.webView",
            "extensionNavigationWaiter = readyPage.waiter",
            "readyPage.waiter.load(",
            "Self.loadBackgroundContent(",
            "Self.waitUntilBackgroundIsReady(",
        )
        navigation_timeouts = (
            (
                initial_readiness,
                "Self.coldExtensionPageNavigationTimeoutNanoseconds",
            ),
            (
                warm_readiness,
                "Self.warmExtensionPageNavigationTimeoutNanoseconds",
            ),
        )
        for lifecycle, expected_navigation_timeout in navigation_timeouts:
            positions = [lifecycle.index(token) for token in lifecycle_tokens]
            self.assertEqual(positions, sorted(positions))
            self.assertIn("remainingReadinessTimeout(until: readinessDeadline)", lifecycle)
            self.assertEqual(lifecycle.count("makeExtensionPage(context: context)"), 1)
            self.assertEqual(
                lifecycle.count("timeoutPolicy: .preserveWebViewForProcessLifetime"),
                1,
            )

            navigation = lifecycle.split("readyPage.waiter.load(", 1)[1].split(
                "timeoutPolicy: .preserveWebViewForProcessLifetime", 1
            )[0]
            self.assertEqual(navigation.count(expected_navigation_timeout), 1)
            self.assertIn(
                "try Self.remainingReadinessTimeout(until: readinessDeadline)",
                navigation,
            )

        prebrowser_setup = session.split(
            "    private func prepareInitialExtensionPage() async throws {\n", 1
        )[1].split("\n    private func inspectPrivateBrowsing", 1)[0]
        configure_optimal = session.split(
            "    private func configureOptimalMode() async throws -> Int {\n", 1
        )[1].split("\n    private func runInstrumentedOptimalConfig", 1)[0]
        optimal_update = session.split(
            "    private func updateEnabledRulesetsForOptimalMode(\n", 1
        )[1].split("\n    private func prepareInitialRulesetUpdateFixture", 1)[0]
        prebrowser_tokens = (
            'print("FLOORP_UBOL_RELEASE_GATE extension-page-ready")',
            'measureOptimalStage("filtering-mode-details")',
            "updateEnabledRulesetsForOptimalMode(",
        )
        prebrowser_positions = [
            prebrowser_setup.index(token) for token in prebrowser_tokens
        ]
        self.assertEqual(prebrowser_positions, sorted(prebrowser_positions))
        self.assertIn(
            "timeoutNanoseconds: try Self.remainingReadinessTimeout(until: readinessDeadline)",
            prebrowser_setup,
        )
        self.assertNotIn('measureOptimalStage("filtering-mode-details")', configure_optimal)
        self.assertNotIn("updateEnabledRulesetsForOptimalMode(", configure_optimal)
        self.assertIn("let total: UInt64 = 60_000_000_000", configure_optimal)
        optimal_update_tokens = (
            'measureOptimalStage("initial-ruleset-fixture")',
            'measureOptimalStage("legacy-ruleset-update")',
            "FloorpUBOLInitialRulesetUpdateValidator.validatedResult(",
            'measureOptimalStage("desired-ruleset-config-save")',
            'measureOptimalStage("post-legacy-readiness")',
            'measureOptimalStage("post-legacy-native-ruleset-verification")',
        )
        optimal_update_positions = [
            optimal_update.index(token) for token in optimal_update_tokens
        ]
        self.assertEqual(optimal_update_positions, sorted(optimal_update_positions))
        desired_save_stage = optimal_update.split(
            'measureOptimalStage("desired-ruleset-config-save")', 1
        )[1].split('measureOptimalStage("post-legacy-readiness")', 1)[0]
        self.assertIn("timeoutNanoseconds: remainingTimeout()", desired_save_stage)

        print_progress = session.split(
            "    private func printOptimalConfigProgress(context: String) async {\n", 1
        )[1].split("\n    private func measureOptimalStage", 1)[0]
        print_progress_tokens = (
            "guard !FloorpNativeWebExtensionProcessLifetimeWebViewRegistry"
            ".mustPreserve(extensionWebView) else {",
            "extensionWebView.floorpCallAsyncJavaScript(",
        )
        print_progress_positions = [
            print_progress.index(token) for token in print_progress_tokens
        ]
        self.assertEqual(print_progress_positions, sorted(print_progress_positions))

        desired_save = session.split(
            "    private func saveDesiredRulesetConfigForOptimalMode(\n", 1
        )[1].split(
            "\n    private func verifyEnabledRulesetsForOptimalModeAfterReadiness", 1
        )[0]
        self.assertIn(
            "let result = try await extensionWebView.floorpCallAsyncJavaScript(",
            desired_save,
        )
        self.assertIn("guard result as? Bool == true else", desired_save)
        self.assertIn(
            '"desired ruleset config save did not return true"',
            desired_save,
        )
        self.assertNotIn("catch", desired_save)
        self.assertNotIn("printOptimalConfigProgress", desired_save)
        self.assertNotIn("String(describing: result)", desired_save)

        instrumentation = source.split(
            "private enum FloorpUBOLOptimalConfigInstrumentationJavaScript {\n", 1
        )[1].split("\n@MainActor\nprivate final class FloorpUBOLReleaseAcceptanceSession", 1)[0]
        desired_save_steps = instrumentation.split(
            'private static let desiredRulesetConfigSaveSteps = """\n', 1
        )[1].split('\n    """', 1)[0]
        measured_steps = instrumentation.split(
            'private static let measuredSteps = """\n', 1
        )[1].split('\n    """', 1)[0]
        self.assertEqual(source.count("await config.saveRulesetConfig()"), 1)
        self.assertEqual(
            source.count("config.rulesetConfig.enabledRulesets = requestedRulesets;"),
            1,
        )
        self.assertIn("await config.saveRulesetConfig()", desired_save_steps)
        self.assertIn("config.rulesetConfig.strictBlockMode = false;", desired_save_steps)
        desired_save_step_tokens = (
            "await config.loadRulesetConfig()",
            "config.rulesetConfig.enabledRulesets = requestedRulesets;",
            "await config.saveRulesetConfig()",
            "browser.storage.local.get('rulesetConfig')",
        )
        desired_save_step_positions = [
            desired_save_steps.index(token) for token in desired_save_step_tokens
        ]
        self.assertEqual(desired_save_step_positions, sorted(desired_save_step_positions))
        self.assertNotIn("saveRulesetConfig", measured_steps)
        self.assertNotIn("enabledRulesets = requestedRulesets", measured_steps)
        self.assertNotIn("${actualPersistedRulesets}", desired_save_steps)
        self.assertNotIn("${expectedPersistedRulesets}", desired_save_steps)

        post_readiness_verification = session.split(
            "    private func verifyEnabledRulesetsForOptimalModeAfterReadiness(\n", 1
        )[1].split("\n    private func prepareInitialRulesetUpdateFixture", 1)[0]
        self.assertIn(
            "browser.declarativeNetRequest.getEnabledRulesets()",
            post_readiness_verification,
        )
        self.assertNotIn("updateEnabledRulesets", post_readiness_verification)
        self.assertIn("guard result as? Bool == true else", post_readiness_verification)
        self.assertIn(
            '"post-readiness ruleset verification did not return true"',
            post_readiness_verification,
        )
        self.assertNotIn("${actual}", post_readiness_verification)
        self.assertNotIn("${expected}", post_readiness_verification)
        self.assertNotIn("String(describing: result)", post_readiness_verification)

        self.assertIn(
            "private static let coldExtensionPageNavigationTimeoutNanoseconds: "
            "UInt64 = 30_000_000_000",
            session,
        )
        self.assertIn(
            "private static let warmExtensionPageNavigationTimeoutNanoseconds: "
            "UInt64 = 5_000_000_000",
            session,
        )
        production_readiness = host_source.split(
            "    private func waitForBundledExtensionInitialization(\n", 1
        )[1].split("\n    private func", 1)[0]
        self.assertIn(
            "let pageNavigationBudget = Self.readinessPageNavigationTimeout(\n"
            "                for: identifier,\n"
            "                mode: mode\n"
            "            )",
            production_readiness,
        )
        self.assertIn(
            "timeoutNanoseconds: min(\n"
            "                        try remainingAttemptTimeout(),\n"
            "                        pageNavigationBudget\n"
            "                    )",
            production_readiness,
        )
        self.assertEqual(
            production_readiness.count(
                "Self.readinessPageNavigationTimeout("
            ),
            1,
        )
        semantic_probe = production_readiness.split(
            "probe.callAsyncJavaScript(", 1
        )[1].split(")\n                }()", 1)[0]
        self.assertNotIn("pageNavigationBudget", semantic_probe)
        production_navigation_timeout = host_source.split(
            "    private static func readinessPageNavigationTimeout(\n"
            "        for identifier: String,\n"
            "        mode: BackgroundReadinessMode\n"
            "    ) -> UInt64 {\n",
            1,
        )[1].split("\n    private func", 1)[0]
        self.assertIn(
            "identifier == FloorpNativeWebExtensionCatalog.uBlockOriginLite.identifier",
            production_navigation_timeout,
        )
        self.assertIn(
            "identifier == FloorpNativeWebExtensionCatalog.darkReader.identifier",
            production_navigation_timeout,
        )
        self.assertIn("case .coldLifecycle = mode", production_navigation_timeout)
        self.assertEqual(
            production_navigation_timeout.count("return 30_000_000_000"),
            2,
        )
        self.assertIn("return 15_000_000_000", production_navigation_timeout)
        self.assertEqual(host_source.count("mode: .coldLifecycle"), 4)

        preserve_timeout = navigation_waiter.split(
            "case .preserveWebViewForProcessLifetime:\n", 1
        )[1].split("self.complete(.failure", 1)[0]
        self.assertIn(
            "FloorpNativeWebExtensionProcessLifetimeWebViewRegistry.retain(webView)",
            preserve_timeout,
        )
        self.assertNotIn("stopLoading()", preserve_timeout)
        self.assertNotIn("navigationDelegate = nil", preserve_timeout)

        japanese_markers = (
            "japanese-enable-rulesets",
            "japanese-count-rules",
            "japanese-restore-session",
            "japanese-wait-scripts",
            "japanese-inspect-registrations",
            "japanese-load-page",
            "japanese-complete",
        )
        marker_positions = [run.index(marker) for marker in japanese_markers]
        self.assertEqual(marker_positions, sorted(marker_positions))
        for marker in japanese_markers:
            self.assertEqual(run.count(marker), 1)

    def test_ubol_private_acceptance_preserves_failed_webkit_topology(self):
        source = (
            ROOT
            / "firefox-ios/firefox-ios-tests/Tests/ClientTests/Coordinators/"
            "FloorpUBOLWebKitDiagnosticsTests.swift"
        ).read_text()
        session = source.split(
            "private final class FloorpUBOLReleaseAcceptanceSession {\n", 1
        )[1].split("\nprivate enum FloorpUBOLDNRDiagnosticError", 1)[0]
        recovery = source.split(
            "private enum FloorpUBOLPrivateBrowsingRecovery {\n", 1
        )[1].split(
            "\n@MainActor\nprivate final class FloorpUBOLReleaseAcceptanceSession", 1
        )[0]
        close = session.split("    func close() {\n", 1)[1].split(
            "\n    private func preserveBrowserEnvironmentForProcessLifetime", 1
        )[0]
        preserve_browser = session.split(
            "    private func preserveBrowserEnvironmentForProcessLifetime(\n", 1
        )[1].split("\n    func run()", 1)[0]
        run = session.split(
            "    func run() async throws -> FloorpUBOLReleaseAcceptanceReport {\n", 1
        )[1].split("\n    private func prepareInitialExtensionPage", 1)[0]
        private_browsing = session.split(
            "    private func inspectPrivateBrowsing(\n", 1
        )[1].split("\n    private func inspectActionPopup", 1)[0]
        normal_return = private_browsing.split(
            'print("FLOORP_UBOL_RELEASE_GATE private-complete")', 1
        )[1]
        normal_readiness = private_browsing.split(
            'print("FLOORP_UBOL_RELEASE_GATE normal-readiness")', 1
        )[1]
        post_retry_loop = private_browsing.split(
            "        guard let result else {\n", 1
        )[1]
        load_and_inspect = session.split(
            "    private func loadAndInspect(\n", 1
        )[1].split("\n    private func inspectCrossHostCustomFilterIsolation", 1)[0]
        custom_cosmetic_states = session.split(
            "    private func customCosmeticFilterStates(\n", 1
        )[1].split("\n    private func verifyFreshAllFramesReplayIsolation", 1)[0]
        inspect_current_page = session.split(
            "    private func inspectCurrentPage(\n", 1
        )[1].split("\n    private func addDynamicAndSessionRules", 1)[0]
        navigation_waiter = source.split(
            "private final class FloorpUBOLNavigationWaiter: NSObject, "
            "WKNavigationDelegate {\n",
            1,
        )[1].split(
            "\n@MainActor\nprivate final class FloorpUBOLDiagnosticControllerDelegate",
            1,
        )[0]

        self.assertIn(
            "private static let privateCosmeticActivationTimeoutNanoseconds: UInt64 "
            "= 30_000_000_000",
            session,
        )
        self.assertIn(
            "private static let privateRealmReadinessTimeoutNanoseconds: UInt64 "
            "= 90_000_000_000",
            session,
        )
        self.assertIn(
            "customCosmeticSettleTimeoutNanoseconds: UInt64 = 15_000_000_000",
            load_and_inspect,
        )
        self.assertIn(
            "customCosmeticSettleTimeoutNanoseconds:\n"
            "                        Self.privateCosmeticActivationTimeoutNanoseconds",
            private_browsing,
        )
        self.assertIn(
            "navigationTimeoutPolicy: .preserveWebViewForProcessLifetime",
            private_browsing,
        )
        self.assertIn("readinessDeadline: readinessDeadline", private_browsing)
        self.assertIn(
            "let localSettleDeadline = Self.makeReadinessDeadline(",
            load_and_inspect,
        )
        self.assertIn(
            "let settleDeadline = readinessDeadline.map {\n"
            "            min(localSettleDeadline, $0)",
            load_and_inspect,
        )
        self.assertIn(
            "timeoutNanoseconds: try Self.boundedTimeout(\n"
            "                    5_000_000_000,\n"
            "                    until: readinessDeadline",
            load_and_inspect,
        )
        self.assertIn(
            "_ = try Self.remainingReadinessTimeout(until: readinessDeadline)",
            load_and_inspect,
        )
        self.assertIn(
            "guard sampleStartedAt < settleDeadline else { break }",
            load_and_inspect,
        )
        self.assertIn(
            "guard sampleFinishedAt < settleDeadline else { break }",
            load_and_inspect,
        )
        sample_order = (
            "let states = try await customCosmeticFilterStates(",
            "if let readinessDeadline {",
            "let sampleFinishedAt = DispatchTime.now().uptimeNanoseconds",
            "guard sampleFinishedAt < settleDeadline else { break }",
            "lastStates = states",
        )
        sample_positions = [load_and_inspect.index(token) for token in sample_order]
        self.assertEqual(sample_positions, sorted(sample_positions))
        self.assertIn(
            "timeoutNanoseconds: try Self.boundedTimeout(\n"
            "                60_000_000_000,\n"
            "                until: readinessDeadline",
            load_and_inspect,
        )
        self.assertIn(
            "_ = try Self.remainingReadinessTimeout(until: readinessDeadline)",
            load_and_inspect,
        )
        self.assertIn(
            "timeoutNanoseconds: UInt64 = 5_000_000_000",
            custom_cosmetic_states,
        )
        self.assertIn(
            "timeoutNanoseconds: timeoutNanoseconds",
            custom_cosmetic_states,
        )
        self.assertIn(
            "timeoutNanoseconds: UInt64 = 60_000_000_000",
            inspect_current_page,
        )
        self.assertIn(
            "timeoutNanoseconds: timeoutNanoseconds",
            inspect_current_page,
        )
        self.assertEqual(private_browsing.count("previousActiveTab: nil"), 2)
        private_markers = ("private-navigation", "private-complete")
        marker_positions = [private_browsing.index(marker) for marker in private_markers]
        self.assertEqual(marker_positions, sorted(marker_positions))
        for marker in private_markers:
            self.assertEqual(private_browsing.count(marker), 1)
        private_tokens = (
            "privateRealmReadinessTimeoutNanoseconds",
            "controller.didFocusWindow(browser.privateWindow)",
            "Self.loadBackgroundContent(",
            "Self.waitUntilBackgroundIsReady(",
            "0..<FloorpUBOLPrivateBrowsingRecovery.maximumAttemptCount",
            "FloorpUBOLPrivateBrowsingRecovery.shouldRetry(",
            "preserveRuntimeOnClose = true",
            "FloorpNativeWebExtensionDeferredWebViewRelease.retain(privateWebView)",
            "FloorpUBOLPrivateBrowsingRecovery.makeReplacementWebView(",
            "browser.privateTab.replaceWebViewForRecovery(replacement)",
            "retainedRuntimeObjects.append(replacement)",
            "await Task.yield()",
            "try await Task.sleep(nanoseconds: min(",
        )
        private_positions = [private_browsing.index(token) for token in private_tokens]
        self.assertEqual(private_positions, sorted(private_positions))
        retry_path = private_browsing.split("            } catch {\n", 1)[1].split(
            "\n        }\n        guard let result else {", 1
        )[0]
        self.assertNotIn("didOpenTab", retry_path)
        self.assertNotIn("didOpenWindow", retry_path)
        self.assertNotIn("didActivateTab", retry_path)
        self.assertNotIn("} catch {", post_retry_loop)

        normal_return_tokens = (
            "browser.privateWebView.isHidden = true",
            "browser.normalWebView.isHidden = false",
            "browser.delegate.focusedWindow = browser.normalWindow",
            "controller.didFocusWindow(browser.normalWindow)",
            "controller.didActivateTab(browser.normalTab, previousActiveTab: nil)",
            'print("FLOORP_UBOL_RELEASE_GATE normal-readiness")',
            "Self.loadBackgroundContent(",
            "Self.waitUntilBackgroundIsReady(",
            'print("FLOORP_UBOL_RELEASE_GATE normal-readiness-complete")',
            "return result",
        )
        normal_return_positions = [
            normal_return.index(token) for token in normal_return_tokens
        ]
        self.assertEqual(normal_return_positions, sorted(normal_return_positions))
        self.assertEqual(
            normal_readiness.count(
                "try Self.remainingReadinessTimeout(until: readinessDeadline)"
            ),
            2,
        )
        self.assertNotIn("makeReadinessDeadline", normal_readiness)
        self.assertNotIn("loadAndInspect(", normal_readiness)
        self.assertNotIn("private-navigation", normal_readiness)

        self.assertIn("static let maximumAttemptCount = 2", recovery)
        self.assertIn("attempt == 0", recovery)
        self.assertIn("!requiresProcessLifetimeRetention", recovery)
        self.assertIn("!isTaskCancelled", recovery)
        self.assertIn("hasRemainingBudget", recovery)
        self.assertIn(
            "FloorpNativeWebExtensionHost.isGesturesIdleDeinitTransition(error)",
            recovery,
        )
        self.assertIn(
            "configuration.websiteDataStore = failedWebView.configuration.websiteDataStore",
            recovery,
        )
        self.assertIn("configuration.webExtensionController = controller", recovery)
        self.assertNotIn("WKWebsiteDataStore.nonPersistent()", recovery)

        self.assertIn("private var preserveRuntimeOnClose = false", session)
        close_tokens = (
            "if !preserveRuntimeOnClose {",
            "retainedExtensionWebView?.floorpTearDownDiagnosticWebViewIfSafe()",
            "controller.delegate = nil",
            "objects.append(contentsOf: retainedRuntimeObjects)",
            "FloorpWebExtensionTestRuntimeRetainer.retain(",
        )
        close_positions = [close.index(token) for token in close_tokens]
        self.assertEqual(close_positions, sorted(close_positions))

        run_tokens = (
            "browser.open(using: controller)",
            "var completedSuccessfully = false",
            "if completedSuccessfully && !preserveRuntimeOnClose {",
            "browser.close(using: controller)",
            "preserveBrowserEnvironmentForProcessLifetime(browser)",
            "let report = FloorpUBOLReleaseAcceptanceReport(",
            "completedSuccessfully = true",
            "return report",
        )
        run_positions = [run.index(token) for token in run_tokens]
        self.assertEqual(run_positions, sorted(run_positions))
        self.assertEqual(run.count("browser.close(using: controller)"), 1)
        self.assertNotIn("defer { browser.close(using: controller) }", run)
        self.assertIn("preserveRuntimeOnClose = true", preserve_browser)
        for retained_object in (
            "browser.normalWebView",
            "browser.privateWebView",
            "browser.normalTab",
            "browser.privateTab",
            "browser.normalWindow",
            "browser.privateWindow",
            "browser.hostController",
            "browser.hostWindow",
            "browser.delegate",
        ):
            self.assertEqual(preserve_browser.count(retained_object), 1)
        self.assertIn(
            "retainedRuntimeObjects.append(contentsOf: objects)",
            preserve_browser,
        )

        self.assertIn("private weak var expectedWebView: WKWebView?", navigation_waiter)
        self.assertIn("private var expectedNavigation: WKNavigation?", navigation_waiter)
        self.assertIn("expectedWebView = webView", navigation_waiter)
        self.assertIn(
            "guard let navigation = webView.load(URLRequest(url: url)) else {",
            navigation_waiter,
        )
        self.assertIn("expectedNavigation = navigation", navigation_waiter)
        self.assertEqual(
            navigation_waiter.count("navigation === expectedNavigation else { return }"),
            3,
        )
        self.assertIn(
            "guard webView === expectedWebView else { return }",
            navigation_waiter,
        )
        self.assertIn("expectedWebView = nil", navigation_waiter)
        self.assertIn("expectedNavigation = nil", navigation_waiter)

    def test_ubol_ruleset_acceptance_uses_the_shipping_foreground_transaction(self):
        source = (
            ROOT
            / "firefox-ios/firefox-ios-tests/Tests/ClientTests/Coordinators/"
            "FloorpUBOLWebKitDiagnosticsTests.swift"
        ).read_text()
        apply_rulesets = source.split(
            "    private func applyRulesets(_ identifiers: [String]) async throws -> [String] {\n",
            1,
        )[1].split("\n    private func setDefaultFilteringMode", 1)[0]

        self.assertIn("browser.runtime.getURL('js/floorp-reconcile.js')", apply_rulesets)
        self.assertIn("module.reconcileProtection({", apply_rulesets)
        self.assertIn("response?.ready !== true", apply_rulesets)
        self.assertIn(
            "timeoutNanoseconds: Self.coldBackgroundReadinessTimeoutNanoseconds",
            apply_rulesets,
        )
        self.assertNotIn("rulesets.enableRulesets", apply_rulesets)

    def test_ubol_release_acceptance_exercises_cold_document_start_before_prewake(self):
        source = (
            ROOT
            / "firefox-ios/firefox-ios-tests/Tests/ClientTests/Coordinators/"
            "FloorpUBOLWebKitDiagnosticsTests.swift"
        ).read_text()
        session = source.split(
            "private final class FloorpUBOLReleaseAcceptanceSession {\n", 1
        )[1].split("\nprivate enum FloorpUBOLDNRDiagnosticError", 1)[0]
        run = session.split(
            "    func run() async throws -> FloorpUBOLReleaseAcceptanceReport {\n", 1
        )[1].split("\n    private func prepareInitialExtensionPage", 1)[0]
        cold_document_start = session.split(
            "    private func verifyDocumentStartAfterBackgroundIdleWindow(\n", 1
        )[1].split("\n    private func verifyBackgroundWakePreservesState", 1)[0]
        cleanup = session.split(
            "    private func removeAcceptanceDNRRules(in webView: WKWebView? = nil) async throws {\n",
            1,
        )[1].split("\n    private func strictBlockStatus", 1)[0]
        report = source.split(
            "private struct FloorpUBOLReleaseAcceptanceReport: Codable {\n", 1
        )[1].split("\nprivate struct FloorpUBOLPopupAcceptance", 1)[0]

        run_tokens = (
            "try await removeAcceptanceDNRRules()",
            "verifyDocumentStartAfterBackgroundIdleWindow(",
            "verifyBackgroundWakePreservesState()",
        )
        positions = [run.index(token) for token in run_tokens]
        self.assertEqual(positions, sorted(positions))

        cold_tokens = (
            "retainedExtensionWebView?.floorpTearDownDiagnosticWebViewIfSafe()",
            "try await Task.sleep(nanoseconds: 35_000_000_000)",
            'print("FLOORP_UBOL_RELEASE_GATE background-wake-document-start")',
            "let result = try await loadAndInspect(",
            "customCosmeticSettleTimeoutNanoseconds:\n"
            "                Self.customCosmeticActivationTimeoutNanoseconds",
            "navigationTimeoutPolicy: .preserveWebViewForProcessLifetime",
        )
        positions = [cold_document_start.index(token) for token in cold_tokens]
        self.assertEqual(positions, sorted(positions))
        for forbidden in (
            "makeExtensionPage(",
            "loadBackgroundContent(",
            "waitUntilBackgroundIsReady(",
        ):
            self.assertNotIn(forbidden, cold_document_start)

        cleanup_tokens = (
            'print("FLOORP_UBOL_RELEASE_GATE background-wake-remove-dynamic")',
            "browser.declarativeNetRequest.updateDynamicRules({",
            "browser.declarativeNetRequest.getDynamicRules()",
            'print("FLOORP_UBOL_RELEASE_GATE background-wake-remove-dynamic-complete")',
            'print("FLOORP_UBOL_RELEASE_GATE background-wake-remove-session")',
            "browser.declarativeNetRequest.updateSessionRules({",
            "browser.declarativeNetRequest.getSessionRules()",
            'print("FLOORP_UBOL_RELEASE_GATE background-wake-remove-session-complete")',
        )
        cleanup_positions = [cleanup.index(token) for token in cleanup_tokens]
        self.assertEqual(cleanup_positions, sorted(cleanup_positions))
        self.assertEqual(
            cleanup.count("browser.declarativeNetRequest.updateDynamicRules({"),
            1,
        )
        self.assertEqual(
            cleanup.count("browser.declarativeNetRequest.updateSessionRules({"),
            1,
        )
        self.assertEqual(cleanup.count("Self.makeReadinessDeadline("), 1)
        self.assertIn("timeoutNanoseconds: 60_000_000_000", cleanup)
        self.assertEqual(
            cleanup.count("try Self.remainingReadinessTimeout(until: cleanupDeadline)"),
            2,
        )
        self.assertIn("guard dynamicRemoved == true else", cleanup)
        self.assertIn("guard sessionRemoved == true else", cleanup)
        self.assertIn(
            '"dynamic acceptance rule cleanup did not remove the rule"',
            cleanup,
        )
        self.assertIn(
            '"session acceptance rule cleanup did not remove the rule"',
            cleanup,
        )
        self.assertNotIn("String(describing:", cleanup)
        self.assertNotIn("try?", cleanup)
        self.assertNotIn("catch", cleanup)
        self.assertNotIn("for attempt", cleanup)

        load_and_inspect = session.split(
            "    private func loadAndInspect(\n", 1
        )[1].split("\n    private func inspectCrossHostCustomFilterIsolation", 1)[0]
        self.assertIn(
            "customCosmeticSettleTimeoutNanoseconds: UInt64 = 15_000_000_000",
            load_and_inspect,
        )
        self.assertIn(
            "private static let customCosmeticActivationTimeoutNanoseconds: UInt64 "
            "= 15_000_000_000",
            session,
        )
        self.assertIn(
            "let localSettleDeadline = Self.makeReadinessDeadline(",
            load_and_inspect,
        )
        self.assertIn(
            "let settleDeadline = readinessDeadline.map {\n"
            "            min(localSettleDeadline, $0)",
            load_and_inspect,
        )
        self.assertIn("let requiredSamples = 8", load_and_inspect)
        self.assertIn("var observedUnexpectedState = false", load_and_inspect)
        self.assertIn(
            "if !expectedCustomCosmeticFilters {\n"
            "                    break\n"
            "                }",
            load_and_inspect,
        )
        self.assertIn(
            "!observedUnexpectedState && consecutiveExpectedSamples >= requiredSamples",
            load_and_inspect,
        )
        self.assertIn(
            "if expectedCustomCosmeticFilters,\n"
            "                   consecutiveExpectedSamples >= requiredSamples",
            load_and_inspect,
        )
        self.assertIn(
            "guard sampleStartedAt < settleDeadline else { break }",
            load_and_inspect,
        )
        self.assertIn(
            "guard sampleFinishedAt < settleDeadline else { break }",
            load_and_inspect,
        )
        self.assertNotIn("for _ in 0..<20", load_and_inspect)

        self.assertIn("let coldDocumentStart: FloorpUBOLPageAcceptance", report)
        self.assertIn("coldDocumentStart.customCosmeticHidden", report)
        self.assertIn("coldDocumentStart.proceduralCosmeticHidden", report)
        self.assertIn("coldDocumentStart.originFallbackCustomCosmeticHidden", report)
        self.assertIn("coldDocumentStart.originFallbackProceduralCosmeticHidden", report)

    def test_ubol_release_acceptance_exercises_origin_fallback_frames(self):
        source = (
            ROOT
            / "firefox-ios/firefox-ios-tests/Tests/ClientTests/Coordinators/"
            "FloorpUBOLWebKitDiagnosticsTests.swift"
        ).read_text()
        session = source.split(
            "private final class FloorpUBOLReleaseAcceptanceSession {\n", 1
        )[1].split("\nprivate enum FloorpUBOLDNRDiagnosticError", 1)[0]
        report = source.split(
            "private struct FloorpUBOLReleaseAcceptanceReport: Codable {\n", 1
        )[1].split("\nprivate struct FloorpUBOLPopupAcceptance", 1)[0]

        self.assertIn('id="floorp-origin-fallback-frame" srcdoc=', session)
        self.assertIn(
            "originFallbackCustom:\n"
            "                    hidden(originFallbackDocument, 'floorp-custom-cosmetic') &&\n"
            "                    hidden(originFallbackDocument, 'floorp-custom-form-control')",
            session,
        )
        self.assertIn("originFallbackProcedural: hidden(", session)
        self.assertIn('id="floorp-cross-origin-frame"', session)
        self.assertIn("!states.crossOriginCustom", session)
        self.assertIn("document.adoptedStyleSheets = [];", session)
        self.assertIn("name.startsWith('data-floorp-ubol-')", session)
        self.assertIn("originFallbackCustomCosmeticHidden: hidden(", session)
        self.assertIn("originFallbackProceduralCosmeticHidden: hidden(", session)
        for page in ("optimal", "crossHostReturn", "privateBrowsing", "coldDocumentStart"):
            self.assertIn(f"{page}.originFallbackCustomCosmeticHidden", report)
            self.assertIn(f"{page}.originFallbackProceduralCosmeticHidden", report)
        self.assertIn("!crossHost.originFallbackCustomCosmeticHidden", report)
        self.assertIn("!crossHost.originFallbackProceduralCosmeticHidden", report)
        self.assertIn("private static let dynamicRuleID = 7_000_001", session)

    def test_webkit_lifecycle_guard_handles_logs_and_grep_failures(self):
        workflow = (ROOT / ".github/workflows/ci.yml").read_text()
        _, guard = self._webkit_lifecycle_guard(workflow)
        script = self._webkit_lifecycle_guard_script(guard)
        log_names = (
            "webview-observer-stability.log",
            "test.log",
            "native-webextension-cold-testOne-attempt-1.log",
            "native-webextension-cold-testTwo-attempt-2.log",
            "ubol-production-host.log",
            "ubol-release-acceptance.log",
        )
        signatures = (
            "Completion handler for function call is no longer reachable",
            "InvalidTransition",
        )

        def run_guard(directory, path=None):
            environment = os.environ.copy()
            environment["RUNNER_TEMP"] = str(directory)
            if path is not None:
                environment["PATH"] = f"{path}{os.pathsep}{environment['PATH']}"
            return subprocess.run(
                ["bash", "-c", script],
                check=False,
                capture_output=True,
                text=True,
                env=environment,
            )

        with tempfile.TemporaryDirectory() as temporary_directory:
            result = run_guard(Path(temporary_directory))
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

        with tempfile.TemporaryDirectory() as temporary_directory:
            directory = Path(temporary_directory)
            (directory / log_names[-1]).write_text(signatures[-1] + "\n")
            result = run_guard(directory)
            self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
            self.assertIn(log_names[-1], result.stdout)

        with tempfile.TemporaryDirectory() as temporary_directory:
            directory = Path(temporary_directory)
            for log_name in log_names:
                (directory / log_name).write_text("clean test output\n")
            result = run_guard(directory)
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

        for log_name in log_names:
            for signature in signatures:
                with self.subTest(log=log_name, signature=signature):
                    with tempfile.TemporaryDirectory() as temporary_directory:
                        directory = Path(temporary_directory)
                        for candidate in log_names:
                            contents = signature if candidate == log_name else "clean"
                            (directory / candidate).write_text(contents + "\n")
                        result = run_guard(directory)
                        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
                        self.assertIn(log_name, result.stdout)

        with tempfile.TemporaryDirectory() as temporary_directory:
            directory = Path(temporary_directory)
            for log_name in log_names:
                (directory / log_name).write_text("clean test output\n")
            for log_name in log_names[2:4]:
                (directory / log_name).write_text(signatures[-1] + "\n")
            result = run_guard(directory)
            self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
            self.assertIn(log_names[2], result.stdout)
            self.assertIn(log_names[3], result.stdout)

        with tempfile.TemporaryDirectory() as temporary_directory:
            directory = Path(temporary_directory)
            for log_name in log_names:
                (directory / log_name).write_text("clean test output\n")
            fake_bin = directory / "fake-bin"
            fake_bin.mkdir()
            fake_grep = fake_bin / "grep"
            fake_grep.write_text("#!/bin/sh\nexit 2\n")
            fake_grep.chmod(0o755)

            result = run_guard(directory, path=fake_bin)
            self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
            self.assertIn("could not be scanned", result.stdout)


if __name__ == "__main__":
    unittest.main()
