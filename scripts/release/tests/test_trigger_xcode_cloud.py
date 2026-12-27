"""Contract tests for the Xcode Cloud deployment trigger."""

import contextlib
import io
import importlib.util
import json
import os
import subprocess
import tempfile
import unittest
from unittest import mock
from pathlib import Path
from types import SimpleNamespace


def load_module():
    module_path = Path(__file__).parent.parent / "trigger-xcode-cloud.py"
    spec = importlib.util.spec_from_file_location("trigger_xcode_cloud", module_path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


trigger = load_module()


WORKFLOW_ID = "workflow-1"
PRODUCT_ID = "product-1"
REPOSITORY_ID = "repository-1"
REFERENCE_ID = "reference-main"
BUNDLE_RESOURCE_ID = "bundle-id-1"
DEFAULT_BROWSER_CAPABILITY_ID = "capability-default-browser"
LIVE_CAPABILITIES_WITHOUT_DEFAULT_BROWSER = [
    "IN_APP_PURCHASE",
    "WEB_BROWSER_PUBLIC_KEY_CREDENTIALS_REQUESTS",
    "MULTIPATH",
    "APP_GROUPS",
]
WORKFLOW_NAME = "Floorp TestFlight Manual"
REPOSITORY_URL = "https://github.com/Floorp-Projects/floorp-ios.git"
APP_ID = "6796708699"
BUNDLE_ID = "app.floorp.Floorp"
CATALOG_TAG = "floorp-catalog-" + "a" * 40


def workflow_response():
    return {
        "data": {
            "type": "ciWorkflows",
            "id": WORKFLOW_ID,
            "attributes": {"name": WORKFLOW_NAME, "isEnabled": True},
            "relationships": {
                "repository": {
                    "data": {"type": "scmRepositories", "id": REPOSITORY_ID}
                },
                "product": {
                    "data": {"type": "ciProducts", "id": PRODUCT_ID}
                }
            },
        },
        "included": [
            {
                "type": "scmRepositories",
                "id": REPOSITORY_ID,
                "attributes": {"httpCloneUrl": REPOSITORY_URL},
            },
            {
                "type": "ciProducts",
                "id": PRODUCT_ID,
                "attributes": {"name": "Floorp", "productType": "APP"},
            }
        ],
    }


def product_response(app_id=APP_ID, bundle_id=BUNDLE_ID):
    return {
        "data": {
            "type": "ciProducts",
            "id": PRODUCT_ID,
            "attributes": {"name": "Floorp", "productType": "APP"},
            "relationships": {
                "app": {"data": {"type": "apps", "id": app_id}}
            },
        },
        "included": [
            {
                "type": "apps",
                "id": app_id,
                "attributes": {"bundleId": bundle_id},
            }
        ],
    }


def references_response(rows=None):
    return {
        "data": rows
        if rows is not None
        else [
            {
                "type": "scmGitReferences",
                "id": REFERENCE_ID,
                "attributes": {
                    "name": "main",
                    "canonicalName": "refs/heads/main",
                    "kind": "BRANCH",
                    "isDeleted": False,
                },
            }
        ],
        "links": {"next": None},
    }


def bundle_ids_response(rows=None):
    return {
        "data": rows
        if rows is not None
        else [
            {
                "type": "bundleIds",
                "id": BUNDLE_RESOURCE_ID,
                "attributes": {"identifier": BUNDLE_ID, "platform": "UNIVERSAL"},
            }
        ],
        "links": {"next": None},
    }


def capabilities_response(capability_types=None):
    if capability_types is None:
        capability_types = LIVE_CAPABILITIES_WITHOUT_DEFAULT_BROWSER + [
            "DEFAULT_WEB_BROWSER"
        ]
    return {
        "data": [
            {
                "type": "bundleIdCapabilities",
                "id": (
                    DEFAULT_BROWSER_CAPABILITY_ID
                    if capability_type == "DEFAULT_WEB_BROWSER"
                    else f"capability-{index}"
                ),
                "attributes": {"capabilityType": capability_type},
            }
            for index, capability_type in enumerate(capability_types)
        ],
        "links": {"next": None},
    }


class FakeAPI:
    def __init__(
        self,
        workflow=None,
        references=None,
        product=None,
        bundle_ids=None,
        capabilities=None,
    ):
        self.workflow = workflow or workflow_response()
        self.references = references or references_response()
        self.product = product or product_response()
        self.bundle_ids = bundle_ids or bundle_ids_response()
        self.capabilities = capabilities or capabilities_response()
        self.calls = []

    def __call__(self, method, path, body=None):
        self.calls.append((method, path, body))
        if path.startswith(f"/v1/ciWorkflows/{WORKFLOW_ID}"):
            return self.workflow
        if path.startswith(f"/v1/ciProducts/{PRODUCT_ID}"):
            return self.product
        if path.startswith(f"/v1/scmRepositories/{REPOSITORY_ID}/gitReferences"):
            return self.references
        if path == f"/v1/scmRepositories/{REPOSITORY_ID}":
            return {"data": workflow_response()["included"][0]}
        if path.startswith("/v1/bundleIds?"):
            return self.bundle_ids
        if path.startswith(
            f"/v1/bundleIds/{BUNDLE_RESOURCE_ID}/bundleIdCapabilities?"
        ):
            return self.capabilities
        raise AssertionError(f"unexpected API request: {method} {path}")


class TriggerContractTests(unittest.TestCase):
    def test_build_request_binds_workflow_and_main_reference(self):
        self.assertEqual(
            trigger.build_request(WORKFLOW_ID, REFERENCE_ID),
            {
                "data": {
                    "type": "ciBuildRuns",
                    "attributes": {},
                    "relationships": {
                        "workflow": {
                            "data": {"type": "ciWorkflows", "id": WORKFLOW_ID}
                        },
                        "sourceBranchOrTag": {
                            "data": {
                                "type": "scmGitReferences",
                                "id": REFERENCE_ID,
                            }
                        },
                    },
                }
            },
        )

    def test_verify_workflow_accepts_the_pinned_xcode_cloud_repository(self):
        api = FakeAPI()
        response, workflow, repository_id, repository, product_id, _product = trigger.verify_workflow(
            api, WORKFLOW_ID, WORKFLOW_NAME, REPOSITORY_URL, APP_ID, BUNDLE_ID
        )
        self.assertEqual(response, workflow_response())
        self.assertEqual(workflow["id"], WORKFLOW_ID)
        self.assertEqual(repository_id, REPOSITORY_ID)
        self.assertEqual(product_id, PRODUCT_ID)
        self.assertEqual(repository["attributes"]["httpCloneUrl"], REPOSITORY_URL)

    def test_verify_workflow_rejects_a_different_repository(self):
        api = FakeAPI()
        with self.assertRaisesRegex(ValueError, "repository mismatch"):
            trigger.verify_workflow(
                api,
                WORKFLOW_ID,
                WORKFLOW_NAME,
                "https://github.com/other/project.git",
                APP_ID,
                BUNDLE_ID,
            )

    def test_verify_workflow_rejects_a_different_workflow_name(self):
        api = FakeAPI()
        with self.assertRaisesRegex(ValueError, "workflow name mismatch"):
            trigger.verify_workflow(
                api, WORKFLOW_ID, "Other workflow", REPOSITORY_URL, APP_ID, BUNDLE_ID
            )

    def test_verify_workflow_rejects_wrong_product_app_or_bundle(self):
        with self.assertRaisesRegex(ValueError, "different app"):
            trigger.verify_workflow(
                FakeAPI(product=product_response(app_id="other-app")),
                WORKFLOW_ID,
                WORKFLOW_NAME,
                REPOSITORY_URL,
                APP_ID,
                BUNDLE_ID,
            )
        with self.assertRaisesRegex(ValueError, "bundle ID"):
            trigger.verify_workflow(
                FakeAPI(product=product_response(bundle_id="other.bundle")),
                WORKFLOW_ID,
                WORKFLOW_NAME,
                REPOSITORY_URL,
                APP_ID,
                BUNDLE_ID,
            )

    def test_signing_preflight_requires_exact_ios_bundle_and_default_browser_capability(self):
        api = FakeAPI()

        result = trigger.verify_distribution_signing_capability(api, BUNDLE_ID)

        self.assertEqual(
            result,
            {
                "bundle_id_resource_id": BUNDLE_RESOURCE_ID,
                "bundle_id_platform": "UNIVERSAL",
                "capability_id": DEFAULT_BROWSER_CAPABILITY_ID,
                "capability_type": "DEFAULT_WEB_BROWSER",
            },
        )
        self.assertEqual(
            [(method, path) for method, path, _ in api.calls],
            [
                (
                    "GET",
                    "/v1/bundleIds"
                    "?filter[identifier]=app.floorp.Floorp"
                    "&filter[platform]=IOS"
                    "&fields[bundleIds]=identifier,platform"
                    "&limit=200",
                ),
                (
                    "GET",
                    f"/v1/bundleIds/{BUNDLE_RESOURCE_ID}/bundleIdCapabilities"
                    "?fields[bundleIdCapabilities]=capabilityType",
                ),
            ],
        )

    def test_signing_preflight_rejects_missing_or_duplicate_bundle_id(self):
        duplicate = bundle_ids_response()["data"] + [
            {
                "type": "bundleIds",
                "id": "bundle-id-2",
                "attributes": {"identifier": BUNDLE_ID, "platform": "UNIVERSAL"},
            }
        ]
        for response, count in (
            (bundle_ids_response([]), 0),
            (bundle_ids_response(duplicate), 2),
        ):
            with self.subTest(count=count):
                with self.assertRaisesRegex(
                    ValueError, f"exactly one registered iOS bundle ID.*found {count}"
                ):
                    trigger.verify_distribution_signing_capability(
                        FakeAPI(bundle_ids=response), BUNDLE_ID
                    )

    def test_signing_preflight_rejects_wrong_identity_and_platform(self):
        for attributes, message in (
            ({"identifier": "other.bundle", "platform": "UNIVERSAL"}, "identifier"),
            ({"identifier": BUNDLE_ID, "platform": "MAC_OS"}, "iOS-compatible"),
            ({"identifier": BUNDLE_ID, "platform": "UNKNOWN"}, "iOS-compatible"),
        ):
            response = bundle_ids_response()
            response["data"][0]["attributes"] = attributes
            with self.subTest(attributes=attributes):
                with self.assertRaisesRegex(ValueError, message):
                    trigger.verify_distribution_signing_capability(
                        FakeAPI(bundle_ids=response), BUNDLE_ID
                    )

    def test_signing_preflight_rejects_missing_or_duplicate_required_capability(self):
        duplicate = capabilities_response(
            ["DEFAULT_WEB_BROWSER", "DEFAULT_WEB_BROWSER"]
        )
        duplicate["data"][1]["id"] = "capability-default-browser-2"
        for response, count in (
            (capabilities_response(LIVE_CAPABILITIES_WITHOUT_DEFAULT_BROWSER), 0),
            (duplicate, 2),
        ):
            with self.subTest(count=count):
                with self.assertRaisesRegex(
                    ValueError, f"DEFAULT_WEB_BROWSER capability; found {count}"
                ):
                    trigger.verify_distribution_signing_capability(
                        FakeAPI(capabilities=response), BUNDLE_ID
                    )

    def test_signing_preflight_rejects_paginated_state(self):
        bundle_response = bundle_ids_response()
        bundle_response["links"]["next"] = "https://api.appstoreconnect.apple.com/v1/next"
        capability_response = capabilities_response()
        capability_response["links"]["next"] = (
            "https://api.appstoreconnect.apple.com/v1/next"
        )
        for api in (
            FakeAPI(bundle_ids=bundle_response),
            FakeAPI(capabilities=capability_response),
        ):
            with self.subTest(calls=api.calls):
                with self.assertRaisesRegex(ValueError, "paginated"):
                    trigger.verify_distribution_signing_capability(api, BUNDLE_ID)

    def test_resolve_branch_rejects_deleted_or_duplicate_references(self):
        api = FakeAPI(
            references=references_response(
                [
                    {
                        "type": "scmGitReferences",
                        "id": "deleted-main",
                        "attributes": {
                            "name": "main",
                            "canonicalName": "refs/heads/main",
                            "kind": "BRANCH",
                            "isDeleted": True,
                        },
                    },
                    {
                        "type": "scmGitReferences",
                        "id": "other-main",
                        "attributes": {
                            "name": "main",
                            "canonicalName": "refs/heads/main",
                            "kind": "BRANCH",
                            "isDeleted": False,
                        },
                    },
                ]
            )
        )
        self.assertEqual(
            trigger.resolve_branch(api, REPOSITORY_ID, "main")["id"], "other-main"
        )

    def test_resolve_branch_requires_exactly_one_live_match(self):
        api = FakeAPI(references=references_response([]))
        with self.assertRaisesRegex(ValueError, "expected one live branch reference"):
            trigger.resolve_branch(api, REPOSITORY_ID, "main")

    def test_resolve_branch_rejects_a_paginated_partial_lookup(self):
        response = references_response()
        response["links"]["next"] = "https://api.appstoreconnect.apple.com/v1/next"
        api = FakeAPI(references=response)
        with self.assertRaisesRegex(ValueError, "paginated"):
            trigger.resolve_branch(api, REPOSITORY_ID, "main")

    def test_resolve_branch_rejects_malformed_pagination_metadata(self):
        response = references_response()
        response["links"] = "not-an-object"
        api = FakeAPI(references=response)
        with self.assertRaisesRegex(ValueError, "pagination is malformed"):
            trigger.resolve_branch(api, REPOSITORY_ID, "main")

    def test_resolve_tag_requires_a_tag_not_a_same_named_branch(self):
        tag_name = CATALOG_TAG
        api = FakeAPI(
            references=references_response(
                [
                    {
                        "type": "scmGitReferences",
                        "id": "tag-reference",
                        "attributes": {
                            "name": tag_name,
                            "canonicalName": f"refs/tags/{tag_name}",
                            "kind": "TAG",
                            "isDeleted": False,
                        },
                    },
                    {
                        "type": "scmGitReferences",
                        "id": "branch-reference",
                        "attributes": {
                            "name": tag_name,
                            "canonicalName": f"refs/heads/{tag_name}",
                            "kind": "BRANCH",
                            "isDeleted": False,
                        },
                    },
                ]
            )
        )
        self.assertEqual(
            trigger.resolve_tag(api, REPOSITORY_ID, tag_name)["id"], "tag-reference"
        )

    def test_resolve_tag_rejects_a_matching_name_with_the_wrong_canonical_namespace(self):
        api = FakeAPI(
            references=references_response(
                [
                    {
                        "type": "scmGitReferences",
                        "id": "misnamed-reference",
                        "attributes": {
                            "name": CATALOG_TAG,
                            "canonicalName": "refs/tags/not-the-candidate-tag",
                            "kind": "TAG",
                            "isDeleted": False,
                        },
                    }
                ]
            )
        )
        with self.assertRaisesRegex(ValueError, "expected one live tag reference"):
            trigger.resolve_tag(api, REPOSITORY_ID, CATALOG_TAG)

    def test_remote_source_head_verification_accepts_the_exact_catalog_tag(self):
        calls = []

        def runner(command, **kwargs):
            calls.append((command, kwargs))
            return subprocess.CompletedProcess(
                command,
                0,
                stdout=f"{'a' * 40}\trefs/tags/{CATALOG_TAG}\n",
                stderr="",
            )

        trigger.verify_remote_source_head(
            REPOSITORY_URL,
            CATALOG_TAG,
            "tag",
            "a" * 40,
            runner=runner,
        )

        self.assertEqual(calls[0][0], [
            "git",
            "ls-remote",
            "--refs",
            REPOSITORY_URL,
            f"refs/tags/{CATALOG_TAG}",
        ])
        self.assertEqual(
            calls[0][1]["timeout"],
            trigger.REMOTE_SOURCE_REFERENCE_TIMEOUT_SECONDS,
        )
        self.assertEqual(calls[0][1]["check"], False)

    def test_remote_source_head_verification_rejects_a_commit_mismatch(self):
        def runner(command, **kwargs):
            return subprocess.CompletedProcess(
                command,
                0,
                stdout=f"{'b' * 40}\trefs/tags/{CATALOG_TAG}\n",
                stderr="",
            )

        with self.assertRaisesRegex(ValueError, "not expected source head"):
            trigger.verify_remote_source_head(
                REPOSITORY_URL,
                CATALOG_TAG,
                "tag",
                "a" * 40,
                runner=runner,
            )

    def test_remote_source_head_verification_rejects_a_missing_tag(self):
        def runner(command, **kwargs):
            return subprocess.CompletedProcess(command, 0, stdout="", stderr="")

        with self.assertRaisesRegex(ValueError, "found 0"):
            trigger.verify_remote_source_head(
                REPOSITORY_URL,
                CATALOG_TAG,
                "tag",
                "a" * 40,
                runner=runner,
            )

    def test_indexed_tag_resolution_retries_only_until_the_tag_appears(self):
        tag_row = {
            "type": "scmGitReferences",
            "id": "tag-reference",
            "attributes": {
                "name": CATALOG_TAG,
                "canonicalName": f"refs/tags/{CATALOG_TAG}",
                "kind": "TAG",
                "isDeleted": False,
            },
        }
        responses = [references_response([]), references_response([tag_row])]
        calls = []

        def api(method, path):
            calls.append(path)
            return responses.pop(0) if len(responses) > 1 else responses[0]

        now = [0.0]

        def sleep(seconds):
            now[0] += seconds

        with contextlib.redirect_stdout(io.StringIO()):
            resolved = trigger.resolve_source_reference_when_indexed(
                api,
                REPOSITORY_ID,
                CATALOG_TAG,
                "tag",
                timeout_seconds=30,
                interval_seconds=10,
                sleep=sleep,
                clock=lambda: now[0],
            )

        self.assertEqual(resolved["id"], "tag-reference")
        self.assertEqual(len(calls), 2)
        self.assertEqual(now[0], 10)

    def test_indexed_tag_resolution_stays_bounded_when_the_tag_never_appears(self):
        calls = []

        def api(method, path):
            calls.append(path)
            return references_response([])

        now = [0.0]

        def sleep(seconds):
            now[0] += seconds

        with contextlib.redirect_stdout(io.StringIO()):
            with self.assertRaisesRegex(ValueError, "found 0"):
                trigger.resolve_source_reference_when_indexed(
                    api,
                    REPOSITORY_ID,
                    CATALOG_TAG,
                    "tag",
                    timeout_seconds=25,
                    interval_seconds=10,
                    sleep=sleep,
                    clock=lambda: now[0],
                )

        self.assertEqual(now[0], 25)
        self.assertEqual(len(calls), 4)

    def test_indexed_tag_resolution_distinguishes_deleted_missing_coexisting_and_unrelated(self):
        def tag_row(
            reference_id="tag-reference",
            name=CATALOG_TAG,
            canonical_name=None,
            deleted=False,
        ):
            return {
                "type": "scmGitReferences",
                "id": reference_id,
                "attributes": {
                    "name": name,
                    "canonicalName": canonical_name or f"refs/tags/{name}",
                    "kind": "TAG",
                    "isDeleted": deleted,
                },
            }

        def run_resolution(response):
            calls = []

            def api(method, path):
                calls.append(path)
                return response

            now = [0.0]

            def sleep(seconds):
                now[0] += seconds

            try:
                with contextlib.redirect_stdout(io.StringIO()):
                    resolved = trigger.resolve_source_reference_when_indexed(
                        api,
                        REPOSITORY_ID,
                        CATALOG_TAG,
                        "tag",
                        timeout_seconds=25,
                        interval_seconds=10,
                        sleep=sleep,
                        clock=lambda: now[0],
                    )
            except ValueError as error:
                return "error", str(error), len(calls), now[0]
            return "resolved", resolved["id"], len(calls), now[0]

        deleted_target = tag_row(reference_id="deleted-target", deleted=True)
        outcome = run_resolution(references_response([deleted_target]))
        self.assertEqual(outcome[0], "error")
        self.assertIn("deleted", outcome[1])
        self.assertEqual((outcome[2], outcome[3]), (1, 0))

        missing_target = run_resolution(references_response([]))
        self.assertEqual(missing_target[0], "error")
        self.assertIn("found 0", missing_target[1])
        self.assertEqual((missing_target[2], missing_target[3]), (4, 25))

        valid_target = tag_row()
        coexisting = run_resolution(references_response([deleted_target, valid_target]))
        self.assertEqual(coexisting, ("resolved", "tag-reference", 1, 0))

        unrelated_name = "floorp-catalog-" + "b" * 40
        unrelated_deleted = tag_row(
            reference_id="unrelated-deleted",
            name=unrelated_name,
            deleted=True,
        )
        wrong_canonical_deleted = tag_row(
            reference_id="wrong-canonical-deleted",
            canonical_name="refs/tags/not-the-candidate-tag",
            deleted=True,
        )
        wrong_kind_deleted = tag_row(
            reference_id="wrong-kind-deleted",
            deleted=True,
        )
        wrong_kind_deleted["attributes"]["kind"] = "BRANCH"
        unrelated_only = run_resolution(references_response([
            unrelated_deleted,
            wrong_canonical_deleted,
            wrong_kind_deleted,
        ]))
        self.assertEqual(unrelated_only[0], "error")
        self.assertIn("found 0", unrelated_only[1])
        self.assertEqual((unrelated_only[2], unrelated_only[3]), (4, 25))

    def test_indexed_tag_resolution_does_not_retry_ambiguous_or_wrong_references(self):
        wrong_canonical = references_response([
            {
                "type": "scmGitReferences",
                "id": "misnamed-reference",
                "attributes": {
                    "name": CATALOG_TAG,
                    "canonicalName": "refs/tags/not-the-candidate-tag",
                    "kind": "TAG",
                    "isDeleted": False,
                },
            }
        ])
        valid_row = {
            "type": "scmGitReferences",
            "id": "tag-reference",
            "attributes": {
                "name": CATALOG_TAG,
                "canonicalName": f"refs/tags/{CATALOG_TAG}",
                "kind": "TAG",
                "isDeleted": False,
            },
        }
        duplicate = dict(valid_row)
        duplicate["id"] = "duplicate-tag-reference"
        ambiguous = references_response([valid_row, duplicate])
        for response, message in (
            (wrong_canonical, "conflicting canonical namespace"),
            (ambiguous, "found 2"),
        ):
            with self.subTest(message=message):
                calls = []

                def api(method, path):
                    calls.append(path)
                    return response

                now = [0.0]

                def sleep(seconds):
                    now[0] += seconds

                with self.assertRaisesRegex(ValueError, message):
                    trigger.resolve_source_reference_when_indexed(
                        api,
                        REPOSITORY_ID,
                        CATALOG_TAG,
                        "tag",
                        timeout_seconds=30,
                        interval_seconds=10,
                        sleep=sleep,
                        clock=lambda: now[0],
                    )

                self.assertEqual(len(calls), 1)
                self.assertEqual(now[0], 0)

    @mock.patch.object(trigger, "verify_remote_source_head", return_value=None)
    def test_missing_tag_resolution_times_out_before_any_build_start(self, _verify_remote_source_head):
        class FakeClient:
            def __init__(self):
                self.writes = []
                self.reference_reads = 0

            @staticmethod
            def load_credentials(arguments):
                return "issuer", "key", Path("/unused/AuthKey.p8")

            @staticmethod
            def make_jwt(*arguments):
                return "jwt"

            def api_call(self, method, path, token):
                if method != "GET":
                    raise AssertionError("write bypassed guarded_write")
                if path.startswith(f"/v1/ciWorkflows/{WORKFLOW_ID}"):
                    return workflow_response()
                if path.startswith(f"/v1/ciProducts/{PRODUCT_ID}"):
                    return product_response()
                if path.startswith(
                    f"/v1/scmRepositories/{REPOSITORY_ID}/gitReferences"
                ):
                    self.reference_reads += 1
                    return references_response([])
                raise AssertionError(f"unexpected read: {method} {path}")

            def guarded_write(self, *arguments):
                self.writes.append(arguments)
                raise AssertionError("Xcode Cloud dispatch must remain unreachable")

        fake_client = FakeClient()
        original_load_client = trigger.load_client
        original_resolver = trigger.resolve_source_reference_when_indexed
        now = [0.0]

        def sleep(seconds):
            now[0] += seconds

        def bounded_resolver(api, repository_id, reference_name, reference_kind):
            return original_resolver(
                api,
                repository_id,
                reference_name,
                reference_kind,
                timeout_seconds=25,
                interval_seconds=10,
                sleep=sleep,
                clock=lambda: now[0],
            )

        trigger.load_client = lambda: fake_client
        trigger.resolve_source_reference_when_indexed = bounded_resolver
        try:
            with contextlib.redirect_stdout(io.StringIO()):
                with self.assertRaisesRegex(ValueError, "found 0"):
                    trigger.run(
                        SimpleNamespace(
                            authorize_mutation=True,
                            expected_head="a" * 40,
                            branch=None,
                            source_tag=CATALOG_TAG,
                            wait=True,
                            workflow_id=WORKFLOW_ID,
                            expected_workflow_name=WORKFLOW_NAME,
                            expected_repository=REPOSITORY_URL,
                            team_id="team-1",
                            app_id=APP_ID,
                            expected_bundle_id=BUNDLE_ID,
                            expected_marketing_version="0.3.0",
                            expected_platform="IOS",
                            expected_min_os_version="18.4",
                        )
                    )
        finally:
            trigger.load_client = original_load_client
            trigger.resolve_source_reference_when_indexed = original_resolver

        self.assertEqual(fake_client.reference_reads, 4)
        self.assertEqual(fake_client.writes, [])
        self.assertEqual(now[0], 25)

    @mock.patch.object(trigger, "verify_remote_source_head", return_value=None)
    def test_deleted_tag_resolution_stops_immediately_before_any_build_start(
        self, _verify_remote_source_head
    ):
        deleted_tag_row = {
            "type": "scmGitReferences",
            "id": "deleted-target",
            "attributes": {
                "name": CATALOG_TAG,
                "canonicalName": f"refs/tags/{CATALOG_TAG}",
                "kind": "TAG",
                "isDeleted": True,
            },
        }

        class FakeClient:
            def __init__(self):
                self.writes = []
                self.reference_reads = 0

            @staticmethod
            def load_credentials(arguments):
                return "issuer", "key", Path("/unused/AuthKey.p8")

            @staticmethod
            def make_jwt(*arguments):
                return "jwt"

            def api_call(self, method, path, token):
                if method != "GET":
                    raise AssertionError("write bypassed guarded_write")
                if path.startswith(f"/v1/ciWorkflows/{WORKFLOW_ID}"):
                    return workflow_response()
                if path.startswith(f"/v1/ciProducts/{PRODUCT_ID}"):
                    return product_response()
                if path.startswith(
                    f"/v1/scmRepositories/{REPOSITORY_ID}/gitReferences"
                ):
                    self.reference_reads += 1
                    return references_response([deleted_tag_row])
                raise AssertionError(f"unexpected read: {method} {path}")

            def guarded_write(self, *arguments):
                self.writes.append(arguments)
                raise AssertionError("Xcode Cloud dispatch must remain unreachable")

        fake_client = FakeClient()
        original_load_client = trigger.load_client
        original_resolver = trigger.resolve_source_reference_when_indexed
        now = [0.0]

        def sleep(seconds):
            now[0] += seconds

        def bounded_resolver(api, repository_id, reference_name, reference_kind):
            return original_resolver(
                api,
                repository_id,
                reference_name,
                reference_kind,
                timeout_seconds=25,
                interval_seconds=10,
                sleep=sleep,
                clock=lambda: now[0],
            )

        trigger.load_client = lambda: fake_client
        trigger.resolve_source_reference_when_indexed = bounded_resolver
        try:
            with contextlib.redirect_stdout(io.StringIO()):
                with self.assertRaisesRegex(ValueError, "deleted"):
                    trigger.run(
                        SimpleNamespace(
                            authorize_mutation=True,
                            expected_head="a" * 40,
                            branch=None,
                            source_tag=CATALOG_TAG,
                            wait=True,
                            workflow_id=WORKFLOW_ID,
                            expected_workflow_name=WORKFLOW_NAME,
                            expected_repository=REPOSITORY_URL,
                            team_id="team-1",
                            app_id=APP_ID,
                            expected_bundle_id=BUNDLE_ID,
                            expected_marketing_version="0.3.0",
                            expected_platform="IOS",
                            expected_min_os_version="18.4",
                        )
                    )
        finally:
            trigger.load_client = original_load_client
            trigger.resolve_source_reference_when_indexed = original_resolver

        self.assertEqual(fake_client.reference_reads, 1)
        self.assertEqual(fake_client.writes, [])
        self.assertEqual(now[0], 0)

    @mock.patch.object(
        trigger,
        "resolve_source_reference_when_indexed",
        side_effect=AssertionError("branch resolution must not use tag indexing retry"),
    )
    @mock.patch.object(trigger, "verify_remote_source_head", return_value=None)
    def test_missing_branch_resolution_is_immediate_before_any_build_start(
        self, _verify_remote_source_head, indexed_resolver
    ):
        class FakeClient:
            def __init__(self):
                self.writes = []
                self.reference_reads = 0

            @staticmethod
            def load_credentials(arguments):
                return "issuer", "key", Path("/unused/AuthKey.p8")

            @staticmethod
            def make_jwt(*arguments):
                return "jwt"

            def api_call(self, method, path, token):
                if method != "GET":
                    raise AssertionError("write bypassed guarded_write")
                if path.startswith(f"/v1/ciWorkflows/{WORKFLOW_ID}"):
                    return workflow_response()
                if path.startswith(f"/v1/ciProducts/{PRODUCT_ID}"):
                    return product_response()
                if path.startswith(
                    f"/v1/scmRepositories/{REPOSITORY_ID}/gitReferences"
                ):
                    self.reference_reads += 1
                    return references_response([])
                raise AssertionError(f"unexpected read: {method} {path}")

            def guarded_write(self, *arguments):
                self.writes.append(arguments)
                raise AssertionError("Xcode Cloud dispatch must remain unreachable")

        fake_client = FakeClient()
        original_load_client = trigger.load_client
        trigger.load_client = lambda: fake_client
        try:
            with self.assertRaisesRegex(ValueError, "found 0"):
                trigger.run(
                    SimpleNamespace(
                        authorize_mutation=True,
                        expected_head="a" * 40,
                        branch="main",
                        source_tag=None,
                        wait=False,
                        workflow_id=WORKFLOW_ID,
                        expected_workflow_name=WORKFLOW_NAME,
                        expected_repository=REPOSITORY_URL,
                        team_id="team-1",
                        app_id=APP_ID,
                        expected_bundle_id=BUNDLE_ID,
                        expected_marketing_version="0.3.0",
                        expected_platform="IOS",
                        expected_min_os_version="18.4",
                    )
                )
        finally:
            trigger.load_client = original_load_client

        self.assertEqual(fake_client.reference_reads, 1)
        self.assertEqual(fake_client.writes, [])
        indexed_resolver.assert_not_called()

    @mock.patch.object(
        trigger,
        "verify_remote_source_head",
        side_effect=ValueError("not expected source head"),
    )
    def test_source_head_mismatch_stops_before_reference_resolution_and_build_start(
        self, verify_remote_source_head
    ):
        class FakeClient:
            def __init__(self):
                self.reference_reads = 0
                self.writes = []

            @staticmethod
            def load_credentials(arguments):
                return "issuer", "key", Path("/unused/AuthKey.p8")

            @staticmethod
            def make_jwt(*arguments):
                return "jwt"

            def api_call(self, method, path, token):
                if method != "GET":
                    raise AssertionError("write bypassed guarded_write")
                if path.startswith(f"/v1/ciWorkflows/{WORKFLOW_ID}"):
                    return workflow_response()
                if path.startswith(f"/v1/ciProducts/{PRODUCT_ID}"):
                    return product_response()
                if path.startswith(
                    f"/v1/scmRepositories/{REPOSITORY_ID}/gitReferences"
                ):
                    self.reference_reads += 1
                    return references_response([])
                raise AssertionError(f"unexpected read: {method} {path}")

            def guarded_write(self, *arguments):
                self.writes.append(arguments)
                raise AssertionError("Xcode Cloud dispatch must remain unreachable")

        fake_client = FakeClient()
        original_load_client = trigger.load_client
        trigger.load_client = lambda: fake_client
        try:
            with self.assertRaisesRegex(ValueError, "not expected source head"):
                trigger.run(
                    SimpleNamespace(
                        authorize_mutation=True,
                        expected_head="a" * 40,
                        branch=None,
                        source_tag=CATALOG_TAG,
                        wait=True,
                        workflow_id=WORKFLOW_ID,
                        expected_workflow_name=WORKFLOW_NAME,
                        expected_repository=REPOSITORY_URL,
                        team_id="team-1",
                        app_id=APP_ID,
                        expected_bundle_id=BUNDLE_ID,
                        expected_marketing_version="0.3.0",
                        expected_platform="IOS",
                        expected_min_os_version="18.4",
                    )
                )
        finally:
            trigger.load_client = original_load_client

        self.assertEqual(verify_remote_source_head.call_count, 1)
        self.assertEqual(fake_client.reference_reads, 0)
        self.assertEqual(fake_client.writes, [])

    def run_tag_remote_change_after_indexing(self, change):
        expected_head = "a" * 40
        events = []
        now = [0.0]
        reference_reads = [0]
        remote = {"sha": expected_head, "missing": False}
        verification_calls = [0]
        final_verification_complete = [False]
        tag_row = {
            "type": "scmGitReferences",
            "id": "tag-reference",
            "attributes": {
                "name": CATALOG_TAG,
                "canonicalName": f"refs/tags/{CATALOG_TAG}",
                "kind": "TAG",
                "isDeleted": False,
            },
        }

        def verify_remote(repository_url, reference_name, reference_kind, head):
            verification_calls[0] += 1
            if verification_calls[0] == 2:
                final_verification_complete[0] = True
            if remote["missing"]:
                label = "missing"
            elif remote["sha"] == expected_head:
                label = "expected"
            else:
                label = "moved"
            events.append(("verify", label))
            self.assertEqual(repository_url, REPOSITORY_URL)
            self.assertEqual(
                (reference_name, reference_kind, head),
                (CATALOG_TAG, "tag", expected_head),
            )
            if remote["missing"]:
                raise ValueError("expected one remote tag reference")
            if remote["sha"] != head:
                raise ValueError("not expected source head")

        class FakeClient:
            def __init__(self):
                self.writes = []

            @staticmethod
            def load_credentials(arguments):
                return "issuer", "key", Path("/unused/AuthKey.p8")

            @staticmethod
            def make_jwt(*arguments):
                return "jwt"

            @staticmethod
            def canonical_state_sha256(value):
                return "f" * 64

            def api_call(self, method, path, token):
                if final_verification_complete[0]:
                    raise AssertionError("API read after final source verification")
                if method != "GET":
                    raise AssertionError("write bypassed guarded_write")
                if path.startswith(f"/v1/ciWorkflows/{WORKFLOW_ID}"):
                    return workflow_response()
                if path.startswith(f"/v1/ciProducts/{PRODUCT_ID}"):
                    return product_response()
                if path.startswith(
                    f"/v1/scmRepositories/{REPOSITORY_ID}/gitReferences"
                ):
                    reference_reads[0] += 1
                    if reference_reads[0] == 1:
                        events.append(("reference", "missing"))
                        return references_response([])
                    if reference_reads[0] == 2:
                        events.append(("reference", "indexed"))
                        if change == "moved":
                            remote["sha"] = "b" * 40
                        elif change == "missing":
                            remote["missing"] = True
                        return references_response([tag_row])
                    raise AssertionError("unexpected extra reference read")
                if path == f"/v1/builds?filter[app]={APP_ID}&sort=-version&limit=200":
                    return {"data": [], "links": {"next": None}}
                if path.startswith("/v1/bundleIds?"):
                    return bundle_ids_response()
                if path.startswith(
                    f"/v1/bundleIds/{BUNDLE_RESOURCE_ID}/bundleIdCapabilities?"
                ):
                    return capabilities_response()
                raise AssertionError(f"unexpected read: {method} {path}")

            def guarded_write(self, *arguments):
                events.append(("guarded_write", len(self.writes) + 1))
                self.writes.append(arguments)
                raise RuntimeError("recorded write stop")

        fake_client = FakeClient()
        original_load_client = trigger.load_client
        original_verify = trigger.verify_remote_source_head
        original_resolver = trigger.resolve_source_reference_when_indexed

        def sleep(seconds):
            events.append(("sleep", seconds))
            now[0] += seconds

        def bounded_resolver(api, repository_id, reference_name, reference_kind):
            return original_resolver(
                api,
                repository_id,
                reference_name,
                reference_kind,
                timeout_seconds=25,
                interval_seconds=10,
                sleep=sleep,
                clock=lambda: now[0],
            )

        failure = None
        trigger.load_client = lambda: fake_client
        trigger.verify_remote_source_head = verify_remote
        trigger.resolve_source_reference_when_indexed = bounded_resolver
        try:
            with contextlib.redirect_stdout(io.StringIO()):
                try:
                    trigger.run(
                        SimpleNamespace(
                            authorize_mutation=True,
                            expected_head=expected_head,
                            branch=None,
                            source_tag=CATALOG_TAG,
                            wait=True,
                            workflow_id=WORKFLOW_ID,
                            expected_workflow_name=WORKFLOW_NAME,
                            expected_repository=REPOSITORY_URL,
                            team_id="team-1",
                            app_id=APP_ID,
                            expected_bundle_id=BUNDLE_ID,
                            expected_marketing_version="0.3.0",
                            expected_platform="IOS",
                            expected_min_os_version="18.4",
                        )
                    )
                except (RuntimeError, ValueError) as error:
                    failure = str(error)
        finally:
            trigger.load_client = original_load_client
            trigger.verify_remote_source_head = original_verify
            trigger.resolve_source_reference_when_indexed = original_resolver

        return events, fake_client.writes, failure, reference_reads[0], now[0]

    def test_tag_start_rechecks_remote_head_after_indexing(self):
        scenarios = {
            "moved": ("not expected source head", 0, "moved"),
            "missing": ("expected one remote tag reference", 0, "missing"),
            "unchanged": ("recorded write stop", 1, "expected"),
        }
        for change, (
            expected_failure, expected_writes, final_state
        ) in scenarios.items():
            with self.subTest(change=change):
                events, writes, failure, reference_reads, elapsed = (
                    self.run_tag_remote_change_after_indexing(change)
                )
                self.assertEqual(reference_reads, 2, events)
                self.assertEqual(elapsed, 10, events)
                self.assertEqual(failure, expected_failure, events)
                self.assertEqual(len(writes), expected_writes, events)
                expected_events = [
                    ("verify", "expected"),
                    ("reference", "missing"),
                    ("sleep", 10),
                    ("reference", "indexed"),
                    ("verify", final_state),
                ]
                if expected_writes:
                    expected_events.append(("guarded_write", 1))
                self.assertEqual(events, expected_events)

    def run_real_guarded_write_boundary_scenario(self, scenario):
        expected_head = "a" * 40
        moved_head = "b" * 40
        retargeted_repository = "https://github.com/Floorp-Projects/floorp-ios-retargeted.git"
        events = []
        state = {
            "remote_sha": expected_head,
            "remote_present": True,
            "apple_repository_url": REPOSITORY_URL,
            "workflow_reads": 0,
            "reference_reads": 0,
            "post_count": 0,
            "posted_sha": None,
        }
        original_verify = trigger.verify_remote_source_head
        original_resolver = trigger.resolve_source_reference_when_indexed
        original_load_client = trigger.load_client

        def fake_git_runner(command, **kwargs):
            if state["remote_present"]:
                stdout = f"{state['remote_sha']}\trefs/tags/{CATALOG_TAG}\n"
                label = "expected" if state["remote_sha"] == expected_head else "moved"
            else:
                stdout = ""
                label = "missing"
            events.append(("git-verify", label))
            return subprocess.CompletedProcess(command, 0, stdout=stdout, stderr="")

        def verify_with_fake_git(repository_url, reference_name, reference_kind, head):
            return original_verify(
                repository_url,
                reference_name,
                reference_kind,
                head,
                runner=fake_git_runner,
            )

        def fast_indexed_resolver(api, repository_id, reference_name, reference_kind):
            now = [0.0]

            def sleep(seconds):
                now[0] += seconds

            return original_resolver(
                api,
                repository_id,
                reference_name,
                reference_kind,
                timeout_seconds=25,
                interval_seconds=10,
                sleep=sleep,
                clock=lambda: now[0],
            )

        def load_client_with_fake_network():
            client = original_load_client()

            def fake_http_request(method, url, headers, body):
                if not url.startswith(client.API_BASE):
                    raise AssertionError(f"unexpected non-Apple URL: {url}")
                path = url[len(client.API_BASE):]
                workflow_path = f"/v1/ciWorkflows/{WORKFLOW_ID}?include=product,repository"
                if method == "GET" and path == workflow_path:
                    state["workflow_reads"] += 1
                    if state["workflow_reads"] == 1:
                        phase = "initial"
                    elif state["workflow_reads"] == 2:
                        phase = "guard"
                    else:
                        raise AssertionError("unexpected extra workflow read")
                    events.append(("workflow-get", phase))
                    if phase == "guard":
                        if scenario == "tag-moved-during-guard-get":
                            state["remote_sha"] = moved_head
                            events.append(("tag", "moved"))
                        elif scenario == "tag-deleted-during-guard-get":
                            state["remote_present"] = False
                            events.append(("tag", "deleted"))
                        elif scenario == "apple-changed-visible-in-guard-response":
                            state["apple_repository_url"] = retargeted_repository
                            events.append(("apple", "visible-change"))
                    response = json.loads(json.dumps(workflow_response()))
                    response["included"][0]["attributes"]["httpCloneUrl"] = state[
                        "apple_repository_url"
                    ]
                    if phase == "guard" and scenario == "apple-changed-after-guard-before-post":
                        state["apple_repository_url"] = retargeted_repository
                        events.append(("apple", "after-guard-change"))
                    return response
                if method == "GET" and path == f"/v1/ciProducts/{PRODUCT_ID}?include=app":
                    return product_response()
                if method == "GET" and path == (
                    f"/v1/scmRepositories/{REPOSITORY_ID}/gitReferences"
                    "?include=repository&limit=200"
                ):
                    state["reference_reads"] += 1
                    if state["reference_reads"] == 1:
                        events.append(("reference", "missing"))
                        return references_response([])
                    events.append(("reference", "indexed"))
                    return references_response([
                        {
                            "type": "scmGitReferences",
                            "id": "tag-reference",
                            "attributes": {
                                "name": CATALOG_TAG,
                                "canonicalName": f"refs/tags/{CATALOG_TAG}",
                                "kind": "TAG",
                                "isDeleted": False,
                            },
                        }
                    ])
                if method == "GET" and path == (
                    f"/v1/builds?filter[app]={APP_ID}&sort=-version&limit=200"
                ):
                    return {"data": [], "links": {"next": None}}
                if method == "GET" and path.startswith("/v1/bundleIds?"):
                    return bundle_ids_response()
                if method == "GET" and path.startswith(
                    f"/v1/bundleIds/{BUNDLE_RESOURCE_ID}/bundleIdCapabilities?"
                ):
                    return capabilities_response()
                if method == "POST" and path == "/v1/ciBuildRuns":
                    state["post_count"] += 1
                    state["posted_sha"] = state["remote_sha"] if state["remote_present"] else None
                    events.append((
                        "post",
                        "expected" if state["posted_sha"] == expected_head
                        else "moved" if state["posted_sha"] == moved_head
                        else "missing",
                    ))
                    return {
                        "data": {
                            "type": "ciBuildRuns",
                            "id": "run-1",
                            "attributes": {"executionProgress": "PENDING"},
                        }
                    }
                if method == "GET" and path in {
                    "/v1/ciBuildRuns/run-1",
                    "/v1/ciBuildRuns/run-1?include=workflow",
                }:
                    run = {
                        "type": "ciBuildRuns",
                        "id": "run-1",
                        "attributes": {
                            "executionProgress": "COMPLETE",
                            "completionStatus": "SUCCEEDED",
                            "sourceCommit": {"commitSha": state["posted_sha"]},
                        },
                    }
                    if path.endswith("include=workflow"):
                        run["relationships"] = {
                            "workflow": {
                                "data": {"type": "ciWorkflows", "id": WORKFLOW_ID}
                            }
                        }
                    return {"data": run, "links": {"next": None}}
                if method == "GET" and path == (
                    "/v1/ciBuildRuns/run-1/relationships/builds?limit=200"
                ):
                    return {
                        "data": [{"type": "builds", "id": "build-96"}],
                        "links": {"next": None},
                    }
                if method == "GET" and path == "/v1/builds/build-96?include=app,preReleaseVersion":
                    return {
                        "data": {
                            "type": "builds",
                            "id": "build-96",
                            "attributes": {
                                "version": "96",
                                "processingState": "VALID",
                                "buildAudienceType": "APP_STORE_ELIGIBLE",
                                "expired": False,
                                "usesNonExemptEncryption": False,
                                "minOsVersion": "18.4",
                            },
                            "relationships": {
                                "app": {"data": {"type": "apps", "id": APP_ID}},
                                "preReleaseVersion": {
                                    "data": {"type": "preReleaseVersions", "id": "train-1"}
                                },
                            },
                        },
                        "included": [
                            {
                                "type": "apps",
                                "id": APP_ID,
                                "attributes": {"bundleId": BUNDLE_ID},
                            },
                            {
                                "type": "preReleaseVersions",
                                "id": "train-1",
                                "attributes": {"version": "0.3.0", "platform": "IOS"},
                            },
                        ],
                        "links": {"next": None},
                    }
                raise AssertionError(f"unexpected boundary request: {method} {path}")

            client._http_request = fake_http_request
            return client

        trigger.verify_remote_source_head = verify_with_fake_git
        trigger.resolve_source_reference_when_indexed = fast_indexed_resolver
        trigger.load_client = load_client_with_fake_network
        failure = None
        report = None
        try:
            with tempfile.TemporaryDirectory() as temporary:
                key = Path(temporary) / "throwaway-key.p8"
                generated = subprocess.run(
                    ["openssl", "ecparam", "-name", "prime256v1", "-genkey", "-noout"],
                    capture_output=True,
                    check=False,
                )
                if generated.returncode != 0:
                    self.skipTest("openssl ecparam unavailable")
                key.write_bytes(generated.stdout)
                key.chmod(0o600)
                environment = {
                    "APP_STORE_CONNECT_ISSUER_ID": "offline-issuer",
                    "APP_STORE_CONNECT_KEY_ID": "offline-key",
                    "APP_STORE_CONNECT_PRIVATE_KEY_PATH": str(key),
                }
                with mock.patch.dict(os.environ, environment):
                    with contextlib.redirect_stdout(io.StringIO()):
                        try:
                            report = trigger.run(
                                SimpleNamespace(
                                    authorize_mutation=True,
                                    expected_head=expected_head,
                                    branch=None,
                                    source_tag=CATALOG_TAG,
                                    wait=True,
                                    workflow_id=WORKFLOW_ID,
                                    expected_workflow_name=WORKFLOW_NAME,
                                    expected_repository=REPOSITORY_URL,
                                    team_id="team-1",
                                    app_id=APP_ID,
                                    expected_bundle_id=BUNDLE_ID,
                                    expected_marketing_version="0.3.0",
                                    expected_platform="IOS",
                                    expected_min_os_version="18.4",
                                )
                            )
                        except Exception as error:
                            failure = f"{type(error).__name__}: {error}"
        finally:
            trigger.verify_remote_source_head = original_verify
            trigger.resolve_source_reference_when_indexed = original_resolver
            trigger.load_client = original_load_client

        return {
            "events": events,
            "post_count": state["post_count"],
            "failure": failure,
            "receipt": None if report is None else report.get("receipt"),
        }

    def assert_boundary_prefix(self, events, expected):
        self.assertEqual(events[:len(expected)], expected)

    def test_real_guarded_write_normal_guard_get_precedes_one_post(self):
        result = self.run_real_guarded_write_boundary_scenario("normal")
        self.assertIsNone(result["failure"])
        self.assertEqual(result["post_count"], 1)
        self.assertIsNotNone(result["receipt"])
        self.assert_boundary_prefix(result["events"], [
            ("workflow-get", "initial"),
            ("git-verify", "expected"),
            ("reference", "missing"),
            ("reference", "indexed"),
            ("git-verify", "expected"),
            ("workflow-get", "guard"),
            ("post", "expected"),
        ])

    def test_real_guarded_write_does_not_recheck_tag_during_guard_get(self):
        scenarios = {
            "tag-moved-during-guard-get": ("moved", "moved"),
            "tag-deleted-during-guard-get": ("deleted", "missing"),
        }
        for scenario, (tag_event, post_state) in scenarios.items():
            with self.subTest(scenario=scenario):
                result = self.run_real_guarded_write_boundary_scenario(scenario)
                self.assertEqual(result["post_count"], 1)
                self.assertIn("CI run head", result["failure"])
                self.assertIn("!= expected", result["failure"])
                self.assert_boundary_prefix(result["events"], [
                    ("workflow-get", "initial"),
                    ("git-verify", "expected"),
                    ("reference", "missing"),
                    ("reference", "indexed"),
                    ("git-verify", "expected"),
                    ("workflow-get", "guard"),
                    ("tag", tag_event),
                    ("post", post_state),
                ])

    def test_real_guarded_write_apple_state_guard_is_not_atomic_with_post(self):
        visible = self.run_real_guarded_write_boundary_scenario(
            "apple-changed-visible-in-guard-response"
        )
        self.assertEqual(visible["post_count"], 0)
        self.assertIn("guarded App Store Connect state changed", visible["failure"])
        self.assertNotIn(("post", "expected"), visible["events"])

        after_guard = self.run_real_guarded_write_boundary_scenario(
            "apple-changed-after-guard-before-post"
        )
        self.assertIsNone(after_guard["failure"])
        self.assertEqual(after_guard["post_count"], 1)
        self.assertIn(("apple", "after-guard-change"), after_guard["events"])
        self.assertLess(
            after_guard["events"].index(("workflow-get", "guard")),
            after_guard["events"].index(("apple", "after-guard-change")),
        )
        self.assertLess(
            after_guard["events"].index(("apple", "after-guard-change")),
            after_guard["events"].index(("post", "expected")),
        )

    def test_parse_arguments_requires_one_source_selector(self):
        common = [
            "--workflow-id", WORKFLOW_ID,
            "--expected-workflow-name", WORKFLOW_NAME,
            "--expected-repository", REPOSITORY_URL,
            "--expected-head", "a" * 40,
            "--team-id", "team-1",
            "--app-id", "app-1",
            "--expected-bundle-id", BUNDLE_ID,
            "--expected-marketing-version", "0.3.0",
            "--expected-platform", "IOS",
            "--expected-min-os-version", "18.4",
            "--output", "/tmp/result.json",
        ]
        with contextlib.redirect_stderr(io.StringIO()):
            with self.assertRaises(SystemExit):
                trigger.parse_arguments(common)
        parsed = trigger.parse_arguments(common + ["--source-tag", CATALOG_TAG])
        self.assertEqual(parsed.source_tag, CATALOG_TAG)
        self.assertIsNone(parsed.branch)

    def test_catalog_tag_build_refuses_async_execution_before_loading_credentials(self):
        arguments = SimpleNamespace(
            authorize_mutation=True,
            expected_head="a" * 40,
            branch=None,
            source_tag=CATALOG_TAG,
            wait=False,
            app_id=APP_ID,
            expected_bundle_id=BUNDLE_ID,
        )
        with self.assertRaisesRegex(ValueError, "must wait for source-commit verification"):
            trigger.run(arguments)

    def test_catalog_tag_requires_a_commit_bound_name_before_loading_credentials(self):
        arguments = SimpleNamespace(
            authorize_mutation=True,
            expected_head="a" * 40,
            branch=None,
            source_tag="floorp-catalog-v0.3.0-b5",
            wait=True,
            app_id=APP_ID,
            expected_bundle_id=BUNDLE_ID,
        )
        with self.assertRaisesRegex(ValueError, "40 lowercase Git SHA"):
            trigger.run(arguments)

    @mock.patch.object(trigger, "verify_remote_source_head", return_value=None)
    def test_run_starts_build_only_through_workflow_bound_guarded_write(self, verify_remote_source_head):
        class FakeClient:
            def __init__(self):
                self.reads = []
                self.writes = []

            @staticmethod
            def load_credentials(arguments):
                return "issuer", "key", Path("/unused/AuthKey.p8")

            @staticmethod
            def make_jwt(*arguments):
                return "jwt"

            def api_call(self, method, path, token):
                self.reads.append((method, path, token))
                if method != "GET":
                    raise AssertionError("write bypassed guarded_write")
                if path.startswith(f"/v1/ciWorkflows/{WORKFLOW_ID}"):
                    return workflow_response()
                if path.startswith(f"/v1/ciProducts/{PRODUCT_ID}"):
                    return product_response()
                if path == "/v1/builds?filter[app]=6796708699&sort=-version&limit=200":
                    return {"data": [], "links": {"next": None}}
                if path.startswith("/v1/bundleIds?"):
                    return bundle_ids_response()
                if path.startswith(
                    f"/v1/bundleIds/{BUNDLE_RESOURCE_ID}/bundleIdCapabilities?"
                ):
                    return capabilities_response()
                if path.startswith(
                    f"/v1/scmRepositories/{REPOSITORY_ID}/gitReferences"
                ):
                    return references_response()
                if path == f"/v1/scmRepositories/{REPOSITORY_ID}":
                    return {"data": workflow_response()["included"][0]}
                raise AssertionError(f"unexpected read: {method} {path}")

            @staticmethod
            def canonical_state_sha256(value):
                if value != workflow_response():
                    raise AssertionError("guard fingerprint did not cover validated workflow")
                return "f" * 64

            def guarded_write(
                self, method, path, token, body, intended_id, prior_state, guard_get
            ):
                self.writes.append(
                    (method, path, token, body, intended_id, prior_state, guard_get)
                )
                return {
                    "data": {
                        "type": "ciBuildRuns",
                        "id": "run-1",
                        "attributes": {"executionProgress": "PENDING"},
                    }
                }

        fake_client = FakeClient()
        original_load_client = trigger.load_client
        trigger.load_client = lambda: fake_client
        try:
            report = trigger.run(
                SimpleNamespace(
                    authorize_mutation=True,
                    expected_head="a" * 40,
                    branch="main",
                    source_tag=None,
                    wait=False,
                    workflow_id=WORKFLOW_ID,
                    expected_workflow_name=WORKFLOW_NAME,
                    expected_repository=REPOSITORY_URL,
                    team_id="team-1",
                    app_id=APP_ID,
                    expected_bundle_id=BUNDLE_ID,
                    expected_marketing_version="0.3.0",
                    expected_platform="IOS",
                    expected_min_os_version="18.4",
                )
            )
        finally:
            trigger.load_client = original_load_client

        self.assertEqual(report["run"]["id"], "run-1")
        self.assertEqual(
            report["signing_preflight"]["capability_type"],
            "DEFAULT_WEB_BROWSER",
        )
        self.assertTrue(all(method == "GET" for method, _, _ in fake_client.reads))
        self.assertIn(
            f"/v1/bundleIds/{BUNDLE_RESOURCE_ID}/bundleIdCapabilities",
            fake_client.reads[-1][1],
        )
        self.assertEqual(len(fake_client.writes), 1)
        method, path, token, encoded, intended, prior, guard = fake_client.writes[0]
        self.assertEqual((method, path, token), ("POST", "/v1/ciBuildRuns", "jwt"))
        self.assertEqual((intended, prior, guard), (
            WORKFLOW_ID,
            "f" * 64,
            f"/v1/ciWorkflows/{WORKFLOW_ID}?include=product,repository",
        ))
        self.assertEqual(
            json.loads(encoded), trigger.build_request(WORKFLOW_ID, REFERENCE_ID)
        )
        self.assertEqual(verify_remote_source_head.call_count, 1)

    @mock.patch.object(trigger, "verify_remote_source_head", return_value=None)
    def test_run_missing_default_browser_capability_never_dispatches(self, _verify_remote_source_head):
        class FakeClient:
            def __init__(self):
                self.writes = []

            @staticmethod
            def load_credentials(arguments):
                return "issuer", "key", Path("/unused/AuthKey.p8")

            @staticmethod
            def make_jwt(*arguments):
                return "jwt"

            @staticmethod
            def canonical_state_sha256(value):
                return "f" * 64

            @staticmethod
            def api_call(method, path, token):
                if path.startswith(f"/v1/ciWorkflows/{WORKFLOW_ID}"):
                    return workflow_response()
                if path.startswith(f"/v1/ciProducts/{PRODUCT_ID}"):
                    return product_response()
                if path.startswith(
                    f"/v1/scmRepositories/{REPOSITORY_ID}/gitReferences"
                ):
                    return references_response()
                if path == f"/v1/builds?filter[app]={APP_ID}&sort=-version&limit=200":
                    return {"data": [], "links": {"next": None}}
                if path.startswith("/v1/bundleIds?"):
                    return bundle_ids_response()
                if path.startswith(
                    f"/v1/bundleIds/{BUNDLE_RESOURCE_ID}/bundleIdCapabilities?"
                ):
                    return capabilities_response(
                        LIVE_CAPABILITIES_WITHOUT_DEFAULT_BROWSER
                    )
                raise AssertionError(f"unexpected read: {method} {path}")

            def guarded_write(self, *arguments):
                self.writes.append(arguments)
                raise AssertionError("Xcode Cloud dispatch must remain unreachable")

        fake_client = FakeClient()
        original_load_client = trigger.load_client
        trigger.load_client = lambda: fake_client
        try:
            with self.assertRaisesRegex(ValueError, "DEFAULT_WEB_BROWSER"):
                trigger.run(
                    SimpleNamespace(
                        authorize_mutation=True,
                        expected_head="a" * 40,
                        branch="main",
                        source_tag=None,
                        wait=False,
                        workflow_id=WORKFLOW_ID,
                        expected_workflow_name=WORKFLOW_NAME,
                        expected_repository=REPOSITORY_URL,
                        team_id="team-1",
                        app_id=APP_ID,
                        expected_bundle_id=BUNDLE_ID,
                        expected_marketing_version="0.3.0",
                        expected_platform="IOS",
                        expected_min_os_version="18.4",
                    )
                )
        finally:
            trigger.load_client = original_load_client

        self.assertEqual(fake_client.writes, [])

    @mock.patch.object(trigger, "verify_remote_source_head", return_value=None)
    def test_waited_run_returns_exact_source_bound_new_build_receipt(self, _verify_remote_source_head):
        class FakeClient:
            @staticmethod
            def load_credentials(arguments):
                return "issuer", "key", Path("/unused/AuthKey.p8")

            @staticmethod
            def make_jwt(*arguments):
                return "jwt"

            @staticmethod
            def canonical_state_sha256(value):
                return "f" * 64

            @staticmethod
            def build_polling_client(*arguments, **kwargs):
                return object()

            @staticmethod
            def wait_ci_run(client, run_id, expected_head, output, dry_run):
                output.write_text(json.dumps({
                    "data": {
                        "type": "ciBuildRuns",
                        "id": run_id,
                        "attributes": {
                            "executionProgress": "COMPLETE",
                            "completionStatus": "SUCCEEDED",
                            "sourceCommit": {"commitSha": expected_head},
                        },
                    }
                }))

            @staticmethod
            def guarded_write(*arguments):
                return {
                    "data": {
                        "type": "ciBuildRuns",
                        "id": "run-1",
                        "attributes": {"executionProgress": "PENDING"},
                    }
                }

            @staticmethod
            def api_call(method, path, token):
                if path.startswith(f"/v1/ciWorkflows/{WORKFLOW_ID}"):
                    return workflow_response()
                if path.startswith(f"/v1/ciProducts/{PRODUCT_ID}"):
                    return product_response()
                if path.startswith(f"/v1/scmRepositories/{REPOSITORY_ID}/gitReferences"):
                    return references_response([
                        {
                            "type": "scmGitReferences",
                            "id": REFERENCE_ID,
                            "attributes": {
                                "name": CATALOG_TAG,
                                "canonicalName": f"refs/tags/{CATALOG_TAG}",
                                "kind": "TAG",
                                "isDeleted": False,
                            },
                        }
                    ])
                if path == f"/v1/scmRepositories/{REPOSITORY_ID}":
                    return {"data": workflow_response()["included"][0]}
                if path == f"/v1/builds?filter[app]={APP_ID}&sort=-version&limit=200":
                    return {
                        "data": [{
                            "type": "builds", "id": "build-95",
                            "attributes": {"version": "95"},
                        }],
                        "links": {"next": None},
                    }
                if path.startswith("/v1/bundleIds?"):
                    return bundle_ids_response()
                if path.startswith(
                    f"/v1/bundleIds/{BUNDLE_RESOURCE_ID}/bundleIdCapabilities?"
                ):
                    return capabilities_response()
                if path == "/v1/ciBuildRuns/run-1?include=workflow":
                    return {
                        "data": {
                            "type": "ciBuildRuns",
                            "id": "run-1",
                            "attributes": {
                                "executionProgress": "COMPLETE",
                                "completionStatus": "SUCCEEDED",
                                "sourceCommit": {"commitSha": "a" * 40},
                            },
                            "relationships": {
                                "workflow": {"data": {"type": "ciWorkflows", "id": WORKFLOW_ID}}
                            },
                        }
                    }
                if path == "/v1/ciBuildRuns/run-1/relationships/builds?limit=200":
                    return {"data": [{"type": "builds", "id": "build-96"}], "links": {"next": None}}
                if path == "/v1/builds/build-96?include=app,preReleaseVersion":
                    return {
                        "data": {
                            "type": "builds",
                            "id": "build-96",
                            "attributes": {
                                "version": "96",
                                "processingState": "VALID",
                                "buildAudienceType": "APP_STORE_ELIGIBLE",
                                "expired": False,
                                "usesNonExemptEncryption": False,
                                "minOsVersion": "18.4",
                            },
                            "relationships": {
                                "app": {"data": {"type": "apps", "id": APP_ID}},
                                "preReleaseVersion": {"data": {"type": "preReleaseVersions", "id": "train-1"}},
                            },
                        },
                        "included": [
                            {"type": "apps", "id": APP_ID, "attributes": {"bundleId": BUNDLE_ID}},
                            {"type": "preReleaseVersions", "id": "train-1", "attributes": {"version": "0.3.0", "platform": "IOS"}},
                        ],
                    }
                raise AssertionError(f"unexpected read: {method} {path}")

        original_load_client = trigger.load_client
        trigger.load_client = lambda: FakeClient()
        try:
            report = trigger.run(SimpleNamespace(
                authorize_mutation=True,
                expected_head="a" * 40,
                branch=None,
                source_tag=CATALOG_TAG,
                wait=True,
                workflow_id=WORKFLOW_ID,
                expected_workflow_name=WORKFLOW_NAME,
                expected_repository=REPOSITORY_URL,
                team_id="team-1",
                app_id=APP_ID,
                expected_bundle_id=BUNDLE_ID,
                expected_marketing_version="0.3.0",
                expected_platform="IOS",
                expected_min_os_version="18.4",
            ))
        finally:
            trigger.load_client = original_load_client

        self.assertEqual(report["receipt"]["run"]["id"], "run-1")
        self.assertEqual(report["receipt"]["build"]["id"], "build-96")
        self.assertEqual(report["receipt"]["build"]["number"], "96")
        self.assertEqual(report["receipt"]["baseline"]["max_build_number"], "95")


if __name__ == "__main__":
    unittest.main()
