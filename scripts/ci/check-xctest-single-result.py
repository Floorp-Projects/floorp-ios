#!/usr/bin/env python3
"""Check one single-attempt XCTest selector in xcresulttool test-results JSON."""

import argparse
import json
import sys
from pathlib import Path


class ValidationError(Exception):
    pass


def _validate_expected_test(expected_test):
    if not isinstance(expected_test, str):
        raise ValidationError("expected test must be a Bundle/Class/method() identifier")
    parts = expected_test.split("/")
    if (
        len(parts) != 3
        or not all(parts)
        or any(part.strip() != part for part in parts)
        or not parts[2].endswith("()")
    ):
        raise ValidationError(f"invalid expected test identifier: {expected_test!r}")


def _children(node, owner):
    children = node.get("children")
    if children is None:
        return []
    if not isinstance(children, list):
        raise ValidationError(f"{owner} children must be an array")
    return children


def _contains_repetition(node):
    if node.get("nodeType") == "Repetition":
        return True
    return any(_contains_repetition(child) for child in node.get("children") or [])


def _validate_case(case, expected_test):
    if _contains_repetition(case):
        raise ValidationError(f"{expected_test} has ambiguous repeated-attempt evidence")
    result = case.get("result")
    if result not in {"Passed", "Failed"}:
        raise ValidationError(f"{expected_test} has no single Passed or Failed result")
    return result


def validate_results(results, expected_test):
    _validate_expected_test(expected_test)
    if not isinstance(results, dict):
        raise ValidationError("results must be a JSON object")
    roots = results.get("testNodes")
    if not isinstance(roots, list) or not roots:
        raise ValidationError("results must contain a nonempty testNodes array")

    cases = []

    def visit(node, bundle=None):
        if not isinstance(node, dict):
            raise ValidationError("every test node must be an object")
        kind = node.get("nodeType")
        if not isinstance(kind, str) or not kind:
            raise ValidationError("every test node must have a nodeType")
        if kind in {"Unit test bundle", "UI test bundle"}:
            bundle = node.get("name")
            if not isinstance(bundle, str) or not bundle or "/" in bundle:
                raise ValidationError("test bundle must have an unambiguous name")
        if kind == "Test Case":
            identifier = node.get("nodeIdentifier")
            if not isinstance(identifier, str) or len(identifier.split("/")) != 2:
                raise ValidationError("test case must have a Class/method() nodeIdentifier")
            if bundle is None:
                raise ValidationError("test case must belong to a test bundle")
            cases.append((f"{bundle}/{identifier}", node))
        for child in _children(node, kind):
            visit(child, bundle)

    for root in roots:
        visit(root)

    unexpected = sorted({identifier for identifier, _ in cases if identifier != expected_test})
    if unexpected:
        raise ValidationError(f"unexpected test cases: {', '.join(unexpected)}")
    matches = [case for identifier, case in cases if identifier == expected_test]
    if not matches:
        raise ValidationError(f"missing test case: {expected_test}")
    if len(matches) != 1:
        raise ValidationError(f"duplicate test case: {expected_test}")

    return _validate_case(matches[0], expected_test)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--results", type=Path, required=True)
    parser.add_argument("--test", required=True, dest="expected_test")
    arguments = parser.parse_args(argv)
    try:
        results = json.loads(arguments.results.read_text(encoding="utf-8"))
        result = validate_results(results, arguments.expected_test)
    except (OSError, UnicodeError, json.JSONDecodeError, ValidationError) as error:
        print(f"Invalid single-attempt XCTest result: {error}", file=sys.stderr)
        return 1
    print(result)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
