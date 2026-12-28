#!/usr/bin/env python3
"""Classify one PR216 comparison-arm failure using only fixed public labels."""

import argparse
import json
import re
import sys
from pathlib import Path

CLASSIFICATIONS = {
    "none",
    "timeout",
    "assertion",
    "process-crash",
    "js-timeout",
    "restore-failure",
    "rollback-failure",
    "missing-evidence",
    "unknown",
}
SOURCES = {"not-applicable", "status", "evidence", "xcresult", "log", "none"}
ERROR_CLASSES = {
    "none",
    "test-failed",
    "xcodebuild-timeout",
    "xcodebuild-timeout-kill",
    "xcodebuild-log-missing",
    "result-missing",
    "result-export",
    "result-checker",
    "result-checker-output",
    "keepalive-evidence-missing",
    "simulator-preparation",
    "simulator-cleanup",
    "teardown-dependency",
    "inconsistent-evidence",
}
RESULTS = {"Passed", "Failed", "unavailable"}
MISSING_EVIDENCE_ERROR_CLASSES = {
    "keepalive-evidence-missing",
    "result-missing",
    "result-export",
    "result-checker",
    "result-checker-output",
    "xcodebuild-log-missing",
}
MAX_XCRESULT_BYTES = 64 * 1024 * 1024
MAX_LOG_BYTES = 8 * 1024 * 1024
MAX_EVIDENCE_BYTES = 1024 * 1024
MAX_SECTION_LINES = 2048
MAX_SECTION_CHARS = 256 * 1024

TEST_IDENTIFIER_RE = re.compile(
    r"^[A-Za-z_][A-Za-z0-9_]*/[A-Za-z_][A-Za-z0-9_]*/[A-Za-z_][A-Za-z0-9_]*\(\)$"
)
EVIDENCE_LINE_RE = re.compile(
    r"^FLOORP_UBOL_STARTUP_STAGE stage=[a-z0-9-]+ category=(?:start|complete|error)"
    r"(?: operation_class=[a-z0-9-]+)? elapsed_ms=[0-9]+$"
)

JS_TIMEOUT_RE = re.compile(
    r"(?:\b(?:javascript|js)\b.{0,100}\b(?:timed\s+out|timeout)\b|"
    r"\b(?:timed\s+out|timeout)\b.{0,100}\b(?:javascript|js)\b)",
    re.IGNORECASE | re.DOTALL,
)
PROCESS_CRASH_RE = re.compile(
    r"(?:test\s+crashed|crashed\s+while\s+running|process\s+(?:exited|terminated)\s+unexpectedly|"
    r"fatal\s+error|signal\s+sig(?:abrt|segv|trap|ill|bus)|unexpectedly\s+found\s+nil)",
    re.IGNORECASE,
)
TIMEOUT_RE = re.compile(
    r"(?:timed\s+out|timeout|exceeded\s+(?:the\s+)?(?:test\s+)?execution\s+time\s+allowance)",
    re.IGNORECASE,
)
RESTORE_RE = re.compile(r"\brestore(?:-failure|-error|d)?\b", re.IGNORECASE)
ROLLBACK_RE = re.compile(r"\brollback(?:-failure|-error|s)?\b", re.IGNORECASE)
ASSERTION_RE = re.compile(
    r"(?:xctassert\w*|xctfail\w*|assertion\s+failed|expectation\s+(?:failed|was\s+not\s+fulfilled)|"
    r"failed\s+to\s+fulfill\s+expectation)",
    re.IGNORECASE,
)


class ValidationError(Exception):
    pass


def outcome(classification, source):
    if classification not in CLASSIFICATIONS or source not in SOURCES:
        raise ValidationError("invalid fixed classification")
    line = "failure_class={} classification_source={}".format(classification, source)
    return {"classification": classification, "source": source, "line": line}


def bounded_text(path, maximum):
    try:
        path = Path(path)
        size = path.stat().st_size
        with path.open("rb") as stream:
            if size > maximum:
                stream.seek(size - maximum)
            return stream.read(maximum).decode("utf-8", "replace")
    except (OSError, ValueError):
        return ""


def validate_expected_test(expected_test):
    if not isinstance(expected_test, str) or not TEST_IDENTIFIER_RE.fullmatch(expected_test):
        raise ValidationError("invalid expected test identifier")


def validate_inputs(xcodebuild_status, result_text, error_class, marker_count, keepalive_marker_count):
    if not isinstance(xcodebuild_status, int) or xcodebuild_status < 0 or xcodebuild_status > 255:
        raise ValidationError("invalid xcodebuild status")
    if result_text not in RESULTS or error_class not in ERROR_CLASSES:
        raise ValidationError("invalid fixed result input")
    for count in (marker_count, keepalive_marker_count):
        if not isinstance(count, int) or count < 0 or count > 1000000:
            raise ValidationError("invalid marker count")


def load_xcresult(path):
    text = bounded_text(path, MAX_XCRESULT_BYTES)
    if not text:
        return None
    try:
        payload = json.loads(text)
    except (ValueError, RecursionError):
        return None
    return payload if isinstance(payload, dict) else None


def iter_children(node):
    children = node.get("children") if isinstance(node, dict) else None
    return children if isinstance(children, list) else []


def find_test_case(payload, expected_test):
    roots = payload.get("testNodes")
    if not isinstance(roots, list):
        return None
    expected_suffix = "/".join(expected_test.split("/")[1:])
    matches = []
    stack = [(root, None) for root in reversed(roots)]
    while stack:
        node, inherited_bundle = stack.pop()
        if not isinstance(node, dict):
            continue
        bundle = inherited_bundle
        kind = node.get("nodeType")
        if kind in {"Unit test bundle", "UI test bundle"}:
            bundle = node.get("name") if isinstance(node.get("name"), str) else None
        if kind == "Test Case" and isinstance(node.get("nodeIdentifier"), str) and bundle:
            identifier = "{}/{}".format(bundle, node["nodeIdentifier"])
            if identifier == expected_test and node["nodeIdentifier"] == expected_suffix:
                matches.append(node)
        for child in reversed(iter_children(node)):
            stack.append((child, bundle))
    return matches[0] if len(matches) == 1 else None


def collect_case_texts(case):
    failure_texts = []
    all_texts = []
    stack = [case]
    while stack:
        node = stack.pop()
        if not isinstance(node, dict):
            continue
        name = node.get("name")
        if isinstance(name, str):
            all_texts.append(name)
            if node.get("nodeType") == "Failure Message":
                failure_texts.append(name)
        stack.extend(reversed(iter_children(node)))
    return failure_texts, all_texts


def scan_texts(texts, assertion_fallback=False):
    combined = "\n".join(texts)
    if not combined:
        return None
    if JS_TIMEOUT_RE.search(combined):
        return "js-timeout"
    if PROCESS_CRASH_RE.search(combined):
        return "process-crash"
    if TIMEOUT_RE.search(combined):
        return "timeout"
    if ROLLBACK_RE.search(combined):
        return "rollback-failure"
    if RESTORE_RE.search(combined):
        return "restore-failure"
    if ASSERTION_RE.search(combined) or assertion_fallback:
        return "assertion"
    return None


def scan_xcresult(path, expected_test):
    payload = load_xcresult(path)
    if payload is None:
        return None
    case = find_test_case(payload, expected_test)
    if case is None or case.get("result") != "Failed":
        return None
    failure_texts, _ = collect_case_texts(case)
    return scan_texts(failure_texts)


def scan_evidence(path):
    text = bounded_text(path, MAX_EVIDENCE_BYTES)
    rollback = False
    restore = False
    for line in text.splitlines()[:1000]:
        if not EVIDENCE_LINE_RE.fullmatch(line):
            continue
        fields = dict(
            field.split("=", 1)
            for field in line.split()
            if "=" in field
        )
        operation_class = fields.get("operation_class", "")
        if fields.get("category") != "error":
            continue
        if operation_class.startswith("rollback-"):
            rollback = True
        elif operation_class.startswith("restore-"):
            restore = True
    if rollback:
        return "rollback-failure"
    if restore:
        return "restore-failure"
    return None


def scan_log(path, expected_test):
    text = bounded_text(path, MAX_LOG_BYTES)
    if not text:
        return None
    bundle, test_class, method = expected_test[:-2].split("/")
    selector = "{}.{} {}".format(bundle, test_class, method)
    target_prefix = "Test Case '-[{}]'".format(selector)
    target_start = target_prefix + " started."
    target_end = re.compile(
        re.escape(target_prefix) + r" (?:passed|failed) \([0-9]+(?:\.[0-9]+)? seconds\)\.$"
    )
    any_boundary = re.compile(
        r"^Test Case '-\[[^]]+\]' (?:started\.|(?:passed|failed) \()"
    )
    in_target = False
    lines = []
    chars = 0
    for line in text.splitlines():
        if not in_target:
            if line == target_start:
                in_target = True
                lines.append(line)
                chars += len(line) + 1
            continue
        if target_end.fullmatch(line):
            lines.append(line)
            break
        if any_boundary.match(line):
            break
        if len(lines) >= MAX_SECTION_LINES or chars >= MAX_SECTION_CHARS:
            break
        lines.append(line)
        chars += len(line) + 1
    if not in_target:
        return None
    return scan_texts(lines)


def classify(*, results_path, log_path, evidence_path, expected_test, xcodebuild_status,
             result_text, error_class, marker_count, keepalive_marker_count):
    try:
        validate_expected_test(expected_test)
        validate_inputs(
            xcodebuild_status,
            result_text,
            error_class,
            marker_count,
            keepalive_marker_count,
        )
    except ValidationError:
        return outcome("unknown", "none")

    if error_class in MISSING_EVIDENCE_ERROR_CLASSES:
        return outcome("missing-evidence", "evidence")
    if xcodebuild_status in {124, 125} or error_class in {"xcodebuild-timeout", "xcodebuild-timeout-kill"}:
        return outcome("timeout", "status")
    if result_text == "Passed" and error_class == "none":
        return outcome("none", "not-applicable")

    xcresult_class = scan_xcresult(results_path, expected_test)
    if xcresult_class is not None:
        return outcome(xcresult_class, "xcresult")

    evidence_class = scan_evidence(evidence_path)
    if evidence_class is not None:
        return outcome(evidence_class, "evidence")

    log_class = scan_log(log_path, expected_test)
    if log_class is not None:
        return outcome(log_class, "log")

    return outcome("unknown", "none")


class PrivateArgumentParser(argparse.ArgumentParser):
    def error(self, message):
        self.exit(2, "invalid classifier arguments\n")


def nonnegative_int(value):
    try:
        number = int(value, 10)
    except (TypeError, ValueError):
        raise argparse.ArgumentTypeError("must be a nonnegative integer")
    if number < 0 or number > 1000000:
        raise argparse.ArgumentTypeError("must be a nonnegative integer")
    return number


def status_int(value):
    number = nonnegative_int(value)
    if number > 255:
        raise argparse.ArgumentTypeError("must be an exit status")
    return number


def main(argv=None):
    parser = PrivateArgumentParser(description=__doc__)
    parser.add_argument("--results", type=Path, default=Path("/nonexistent-pr216-results"))
    parser.add_argument("--log", type=Path, default=Path("/nonexistent-pr216-log"))
    parser.add_argument("--evidence", type=Path, default=Path("/nonexistent-pr216-evidence"))
    parser.add_argument("--test", default="")
    parser.add_argument("--xcodebuild-status", type=status_int, default=1)
    parser.add_argument("--result", default="unavailable")
    parser.add_argument("--error-class", default="test-failed")
    parser.add_argument("--marker-count", type=nonnegative_int, default=0)
    parser.add_argument("--keepalive-marker-count", type=nonnegative_int, default=0)
    try:
        arguments = parser.parse_args(argv)
    except SystemExit as error:
        return int(error.code or 0)
    try:
        result = classify(
            results_path=arguments.results,
            log_path=arguments.log,
            evidence_path=arguments.evidence,
            expected_test=arguments.test,
            xcodebuild_status=arguments.xcodebuild_status,
            result_text=arguments.result,
            error_class=arguments.error_class,
            marker_count=arguments.marker_count,
            keepalive_marker_count=arguments.keepalive_marker_count,
        )
    except (OSError, ValueError, ValidationError):
        result = outcome("unknown", "none")
    print(result["line"])
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
