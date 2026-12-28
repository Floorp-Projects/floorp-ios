#!/usr/bin/env python3
"""Prepare the disposable PR216 uBO Lite diagnostics package in a runner checkout."""

from __future__ import annotations

import argparse
import binascii
import copy
import hashlib
import io
import json
import os
from pathlib import Path, PurePosixPath
import shutil
import stat
import struct
import subprocess
import sys
import tempfile
import zipfile


BASE_ARCHIVE_SHA256 = "62413b4155da10696fcdd45f28a898f7e3bc7e4653e2cf8a9a23ce4413f37f45"
PATCH_SHA256 = "e6d5673eae6d96544fc87d218f957f99d2b6d709beb0d2ee797e2ebfd2563aba"
PATCHED_ARCHIVE_SHA256 = "c14586e4d909761a81f90d3103d393721cf4e121d40dfacbf2dd27bff0545201"
ARCHIVE_RELATIVE_PATH = "firefox-ios/Floorp/NativeWebExtensions/Bundled/uBOLite-floorp-ios-2026.825.1619.zip"
PATCH_RELATIVE_PATH = "scripts/ci/pr216-ubol-settings-restore-diagnostics.patch"
VERIFIER_RELATIVE_PATH = "scripts/native-webextensions/verify_bundled_extensions.py"
VERIFIER_ORIGINAL_SHA256 = "77dfa0f9248f5147dd6690dfcd9a7dfb82641d197f56e268b8fbdb1244fbb612"
MANIFEST_SHA256 = "09e37f502f2865c8de7733681ba3580cdd088ee0d1f0f36233e8c156c3227f28"
ARCHIVE_ENTRY_COUNT = 909
ARCHIVE_NAME_INVENTORY_SHA256 = "fc0dcb54b0b466a70d4ae4625393561d1bebaee2632a5ff5f689ad09b57df0ce"
RULESET_PAYLOAD_SHA256 = "347f9755b3091f7812676002e6264828434b30be9bb681671befba17477fcc72"
MAX_PACKAGE_BYTE_COUNT = 64 * 1048576
TARGET_MODULES = (
    "js/debug.js",
    "js/floorp-reconcile.js",
    "js/backup-restore.js",
    "js/ruleset-manager.js",
    "js/ext-compat.js",
)
BASE_MODULE_SHA256 = {
    "js/debug.js": "0cc4733bdfdc208bf1da6bb565358c921a6a4d0bfdd6df274f06fe675c2d22b7",
    "js/floorp-reconcile.js": "32eb78fd501a5801054c3cda349dc05f439df4fa20c7661807ecd86e54e781b7",
    "js/backup-restore.js": "09dbc0518df0deafea3502d72a8bba66fe0394b5d7b88ccbf227a8ccfcfa921a",
    "js/ruleset-manager.js": "1dc84f8cef62d9b21c3134b70cb4b205562ae834583f79791619658a04ca87d8",
    "js/ext-compat.js": "c57adf33fb80c5d4534e7bec68731d4a18cea840113eba438c7898230bb9c9ca",
}
PATCHED_MODULE_SHA256 = {
    "js/debug.js": "7f9ffa2c5e2131cd119d4e5d327a9189cb4306084fa2de9940125ab5d670aeef",
    "js/floorp-reconcile.js": "59ffd65ebb2e9ba018e77b95646ccbe3c2fdc573365e6c038033b57404269645",
    "js/backup-restore.js": "b7f74a28a54d345add1c620c25db200b2657e1f12fe40640edf499f49563ab05",
    "js/ruleset-manager.js": "b7bc02400e5d0bc495961251579abfdf0fa412f7d85340cbe410111852a4df69",
    "js/ext-compat.js": "435668c461142e8c36f9858e636903a9ff97ecd996be64561b7c6cb27758e567",
}
INTEGRATION_TEST_RELATIVE_PATH = (
    "firefox-ios/firefox-ios-tests/Tests/ClientTests/Coordinators/"
    "FloorpNativeWebExtensionIntegrationTests.swift"
)
DIGEST_REFERENCE_COUNTS = {
    "firefox-ios/Floorp/NativeWebExtensions/FloorpNativeWebExtensionModels.swift": 1,
    "firefox-ios/Floorp/NativeWebExtensions/Bundled/uBOLite-floorp-ios-2026.825.1619.provenance.json": 1,
    INTEGRATION_TEST_RELATIVE_PATH: 1,
    "docs/app-review-notes-native-webextensions.md": 2,
    "docs/floorp-ios-wkwebextension-native-replacement-design.md": 1,
    VERIFIER_RELATIVE_PATH: 1,
}
PINNED_DIGEST_REFERENCE_PRE_SHA256 = {
    "firefox-ios/Floorp/NativeWebExtensions/FloorpNativeWebExtensionModels.swift": "92b2eadce80060054e7766d6207287c0d67fc21a8cf0e6894a83f5b47e7f7ad6",
    "firefox-ios/Floorp/NativeWebExtensions/Bundled/uBOLite-floorp-ios-2026.825.1619.provenance.json": "021b13fb95fe26c140b1428238983e2307114ac7b5699b3784237f556640e831",
    INTEGRATION_TEST_RELATIVE_PATH: "b3a8ea8a5187c2157480f77d8776b2266b79151a19e58543eb0e3a819fcc33b9",
    "docs/app-review-notes-native-webextensions.md": "6cac4f7e5e1c179b993eb0943c29a90517a7bf79bba5e96524db2aa0f8019b59",
    "docs/floorp-ios-wkwebextension-native-replacement-design.md": "5cd7a59a3cbc5d3d0c6fdfb03edd3400927c8cb07caa26aaafd1846066a948bd",
    VERIFIER_RELATIVE_PATH: VERIFIER_ORIGINAL_SHA256,
}
PROTECTED_FILE_SHA256 = {
    ".github/workflows/ci.yml": "914c1a93bade1101dee6a0e4a4f7ef54ada3ad51cd218f8fbd4ffa73e9445382",
    ".github/workflows/pr216-intel-comparison.yml": "199875ee02e7630d79faaf4a9d91c587cf40f0a83295f5a47fb22e09e9686a57",
    "firefox-ios/firefox-ios-tests/Tests/FloorpCI.xctestplan": "24c938840430b36685ae17a0f95d48183b1506f8d6bc206cfdd4f90a9069ec1e",
    "firefox-ios/firefox-ios-tests/Tests/ClientTests/Coordinators/FloorpUBOLWebKitDiagnosticsTests.swift": "e5d64485add617ccf72a44b164def7af6b990165dfa3d8565202d53d2f7b8f03",
    "firefox-ios/Floorp/NativeWebExtensions/FloorpNativeWebExtensionInstaller.swift": "60f79346cab3d5d4e1243d98873fd68b598f81c6530169b8a83c0965e4eff6fa",
    "firefox-ios/Floorp/NativeWebExtensions/FloorpNativeWebExtensionHost.swift": "f5dccc51a1a05191a415d5f840a994985898a1788fbcfb5bb77686761a07e9f0",
    "scripts/release/validate-floorp-ci-release-gate.py": "c338dbb7021e8a8f61ade84421cb22c20f450942ecd83232ea42bdf598948a1a",
}
RELEASE_ACCEPTANCE_SELECTOR = (
    "ClientTests/FloorpUBOLWebKitDiagnosticsTests/testOfficialUBOLReleaseAcceptanceGates"
)
PRODUCTION_HOST_SELECTOR = (
    "ClientTests/FloorpNativeWebExtensionIntegrationTests/"
    "testBundledUBOLBlocksProductionHostTabsAndRendersDashboard"
)
CATALOG_SELECTOR = (
    "ClientTests/FloorpNativeWebExtensionIntegrationTests/"
    "testBundledUBOLCatalogPackageIsVerifiedLoadsAndDeclaresDNRAndUI"
)
PRODUCTION_KEEPALIVE_SELECTOR = PRODUCTION_HOST_SELECTOR + "KeepaliveComparison"
CATALOG_KEEPALIVE_SELECTOR = CATALOG_SELECTOR + "KeepaliveComparison"
JS_DIAGNOSTIC_HOOK_REQUIREMENTS = {
    "js/debug.js": (
        "const diagnosticStages = new Set([",
        "'reconcile-dnr-read',",
        "'reconcile-dnr-mutation',",
        "'reconcile-dnr-verification',",
        "'reconcile-dnr-match',",
        "stage.startsWith('reconcile-dnr-')",
        "globalThis.webkit?.messageHandlers?.floorpUBOLStartupStage",
        "handler.postMessage(payload);",
        "export async function measureFloorpProtectionDiagnostic",
        "payload.operationClass",
    ),
    "js/floorp-reconcile.js": (
        "reconcileDnrDiagnosticToken",
        "'reconcile-dnr-match',",
        "if ( await enabledRulesetsMatch(rulesetConfig.enabledRulesets) === false )",
        "markFloorpProtectionDiagnostic(",
        "throw new Error('Foreground static ruleset readback mismatch');",
    ),
    "js/backup-restore.js": (
        "measureFloorpProtectionDiagnostic,",
        "measureRestore('restore-validate'",
        "measureRestore('restore-commit'",
        "restoreDiagnostic.operationClass",
        "rollbackDiagnostic.operationClass",
        "throw new AggregateError(",
    ),
    "js/ext-compat.js": (
        "export function runSafariDNROperation(operation, leaseWaitStage)",
        "const dnrLocalDiagnosticStages = new Set([",
        "'dnr-local-static-readiness-wait',",
        "'dnr-local-static-lease-wait',",
        "'dnr-local-static-marker-read',",
        "'dnr-local-static-keeper',",
        "'dnr-local-static-ruleset-snapshot',",
        "'dnr-local-static-marker-invalidate',",
        "'dnr-local-static-native-write',",
        "'dnr-local-static-readback',",
        "'dnr-local-static-rollback-read',",
        "'dnr-local-static-rollback-write',",
        "'dnr-local-static-rollback-readback',",
        "'dnr-local-static-marker-restore',",
        "'dnr-local-dynamic-keeper-write',",
        "'dnr-local-session-keeper-write',",
        "'dnr-local-dynamic-write-lease-wait',",
        "'dnr-local-dynamic-update-keeper-pre',",
        "'dnr-local-dynamic-update-snapshot',",
        "'dnr-local-dynamic-native-write',",
        "'dnr-local-dynamic-confirm-read',",
        "'dnr-local-dynamic-update-keeper-post',",
        "'dnr-local-session-write-lease-wait',",
        "'dnr-local-session-update-keeper-pre',",
        "'dnr-local-session-update-snapshot',",
        "'dnr-local-session-native-write',",
        "'dnr-local-session-confirm-read',",
        "'dnr-local-session-update-keeper-post',",
        "payload.operationClass = 'reconcile-dnr';",
        "handler.postMessage(payload);",
    ),
    "js/ruleset-manager.js": (
        "const reconcileDnrDiagnosticToken = Object.freeze({ floorpReconcileDnr: true });",
        "function beginReconcileDnrDiagnostic",
        "function endReconcileDnrDiagnostic",
        "'reconcile-dnr-read',",
        "'reconcile-dnr-mutation',",
        "'reconcile-dnr-verification',",
        "localRead(RULESET_RECONCILIATION_KEY)",
        "updateDynamicAndSessionRules()",
        "updateEnabledRulesets(",
        "getAvailableStaticRuleCount()",
    ),
}
SWIFT_DIAGNOSTIC_HELPER_REQUIREMENTS = (
    '"keepalive-catalog-reconcile-protection": 210_000',
    '"keepalive-user-rule-final-restore": 75_000',
    'if keepaliveElapsedLimit == nil, body["pingCount"] != nil',
    "operationClass == nil",
    "elapsed.int64Value <= keepaliveElapsedLimit",
    "pingCount.intValue <= 99",
    'pingCountField = " ping_count=\\(pingCount.intValue)"',
    "assertKeepaliveStageValidationEnforcesFixedBounds()",
    "assertReconcileDNRDetailedStageValidationEnforcesFixedContract()",
    "\"reconcile-dnr-read\",",
    "\"reconcile-dnr-mutation\",",
    "\"reconcile-dnr-verification\",",
    "\"reconcile-dnr-match\",",
    "\"dnr-local-static-readiness-wait\",",
    "\"dnr-local-static-lease-wait\",",
    "\"dnr-local-static-marker-read\",",
    "\"dnr-local-static-keeper\",",
    "\"dnr-local-static-ruleset-snapshot\",",
    "\"dnr-local-static-marker-invalidate\",",
    "\"dnr-local-static-native-write\",",
    "\"dnr-local-static-readback\",",
    "\"dnr-local-static-rollback-read\",",
    "\"dnr-local-static-rollback-write\",",
    "\"dnr-local-static-rollback-readback\",",
    "\"dnr-local-static-marker-restore\",",
    "\"dnr-local-dynamic-keeper-write\",",
    "\"dnr-local-session-keeper-write\",",
    "\"dnr-local-dynamic-write-lease-wait\",",
    "\"dnr-local-dynamic-update-keeper-pre\",",
    "\"dnr-local-dynamic-update-snapshot\",",
    "\"dnr-local-dynamic-native-write\",",
    "\"dnr-local-dynamic-confirm-read\",",
    "\"dnr-local-dynamic-update-keeper-post\",",
    "\"dnr-local-session-write-lease-wait\",",
    "\"dnr-local-session-update-keeper-pre\",",
    "\"dnr-local-session-update-snapshot\",",
    "\"dnr-local-session-native-write\",",
    "\"dnr-local-session-confirm-read\",",
    "\"dnr-local-session-update-keeper-post\",",
    "for invalidOperationClass in [\"restore-begin\", \"unknown\"]",
    "240_000_000_000",
    "extensionUserContentController.add(",
    "FloorpUBOLStartupStageScriptMessageHandler.messageHandlerName",
)
EXPECTED_INVOCATION = (
    "python3 scripts/ci/prepare-pr216-diagnostics.py --repository-root "
    '"$GITHUB_WORKSPACE" --report "$RUNNER_TEMP/pr216-diagnostics-preparation.json"'
)
LOCAL_HEADER = struct.Struct("<IHHHHHIIIHH")
CENTRAL_HEADER = struct.Struct("<IHHHHHHIIIHHHHHII")
END_HEADER = struct.Struct("<IHHHHIIH")


class PreparationError(Exception):
    pass


def require(condition: bool, message: str) -> None:
    if not condition:
        raise PreparationError(message)


def sha256_bytes(value: bytes) -> str:
    return hashlib.sha256(value).hexdigest()


def sha256_file(path: Path) -> str:
    return sha256_bytes(path.read_bytes())


def repository_path(root: Path, relative_path: str) -> Path:
    posix_path = PurePosixPath(relative_path)
    require(
        not posix_path.is_absolute() and ".." not in posix_path.parts and "\\" not in relative_path,
        f"unsafe repository-relative path: {relative_path}",
    )
    return root.joinpath(*posix_path.parts)


def regular_file(root: Path, relative_path: str) -> Path:
    path = repository_path(root, relative_path)
    require(path.is_file() and not path.is_symlink(), f"missing regular file: {relative_path}")
    return path


def name_inventory_digest(names: list[str]) -> str:
    return sha256_bytes(("\n".join(sorted(names)) + "\n").encode("utf-8"))


def ruleset_payload_digest(payload_hashes: dict[str, str], payload_sizes: dict[str, int]) -> str:
    digest = hashlib.sha256()
    count = 0
    for name in sorted(name for name in payload_hashes if name.startswith("rulesets/")):
        digest.update(name.encode("utf-8"))
        digest.update(b"\0")
        digest.update(payload_sizes[name].to_bytes(8, "big"))
        digest.update(bytes.fromhex(payload_hashes[name]))
        count += 1
    require(count == 379, f"unexpected ruleset payload count: {count}")
    return digest.hexdigest()


def inspect_archive(raw: bytes, label: str) -> dict[str, object]:
    require(len(raw) < 0xFFFFFFFF, f"{label} exceeds the non-ZIP64 size limit")
    try:
        with zipfile.ZipFile(io.BytesIO(raw)) as package:
            require(package.comment == b"", f"{label} has an unexpected archive comment")
            infos = package.infolist()
            names = [info.filename for info in infos]
            require(len(names) == len(set(names)), f"{label} contains duplicate ZIP entries")
            require(names == sorted(names), f"{label} entries are not in deterministic sorted order")
            for info in infos:
                posix_path = PurePosixPath(info.filename)
                require(info.filename.isascii(), f"non-ASCII ZIP entry in {label}: {info.filename}")
                require(
                    not posix_path.is_absolute()
                    and ".." not in posix_path.parts
                    and "\\" not in info.filename,
                    f"unsafe ZIP entry in {label}: {info.filename}",
                )
                require(
                    not info.filename.endswith((".orig", ".rej")),
                    f"unexpected patch artifact in {label}: {info.filename}",
                )
                require(info.flag_bits == 0, f"unsupported ZIP flags in {label}: {info.filename}")
                require(info.extra == b"", f"unsupported ZIP extra field in {label}: {info.filename}")
                require(info.comment == b"", f"unsupported ZIP entry comment in {label}: {info.filename}")
                require(info.volume == 0, f"unexpected multi-volume marker in {label}: {info.filename}")
            payload_hashes: dict[str, str] = {}
            payload_sizes: dict[str, int] = {}
            payload_crcs: dict[str, int] = {}
            selected_payloads: dict[str, bytes] = {}
            for info in infos:
                with package.open(info) as handle:
                    payload = handle.read()
                payload_hashes[info.filename] = sha256_bytes(payload)
                payload_sizes[info.filename] = len(payload)
                payload_crcs[info.filename] = binascii.crc32(payload) & 0xFFFFFFFF
                require(
                    payload_crcs[info.filename] == info.CRC,
                    f"CRC readback mismatch in {label}: {info.filename}",
                )
                if info.filename == "manifest.json" or info.filename in TARGET_MODULES:
                    selected_payloads[info.filename] = payload
    except (zipfile.BadZipFile, RuntimeError, OSError) as error:
        raise PreparationError(f"invalid ZIP archive {label}: {error}") from error
    return {
        "infos": infos,
        "names": names,
        "payload_hashes": payload_hashes,
        "payload_sizes": payload_sizes,
        "payload_crcs": payload_crcs,
        "selected_payloads": selected_payloads,
    }


def validate_manifest_and_blocking(inspection: dict[str, object], label: str) -> dict[str, object]:
    selected = inspection["selected_payloads"]
    assert isinstance(selected, dict)
    manifest_bytes = selected.get("manifest.json")
    require(isinstance(manifest_bytes, bytes), f"{label} is missing manifest.json")
    require(sha256_bytes(manifest_bytes) == MANIFEST_SHA256, f"{label} manifest payload changed")
    try:
        manifest = json.loads(manifest_bytes.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as error:
        raise PreparationError(f"{label} manifest is invalid: {error}") from error
    require(isinstance(manifest, dict), f"{label} manifest is not an object")
    require(manifest.get("manifest_version") == 3, f"{label} manifest version changed")
    require(manifest.get("version") == "2026.825.1619", f"{label} extension version changed")
    safari = manifest.get("browser_specific_settings", {}).get("safari", {})
    require(safari.get("strict_min_version") == "26.0", f"{label} Safari minimum version changed")
    permissions = set(manifest.get("permissions", []))
    require(
        {
            "declarativeNetRequest",
            "declarativeNetRequestFeedback",
            "declarativeNetRequestWithHostAccess",
        }.issubset(permissions),
        f"{label} declarativeNetRequest permissions changed",
    )
    rule_resources = manifest.get("declarative_net_request", {}).get("rule_resources", [])
    require(isinstance(rule_resources, list), f"{label} rule_resources is not a list")
    require(len(rule_resources) == 51, f"{label} rule_resources count changed")
    names = set(inspection["names"])
    assert isinstance(names, set)
    enabled_count = 0
    for ruleset in rule_resources:
        require(isinstance(ruleset, dict), f"{label} contains a non-object ruleset")
        path = ruleset.get("path")
        require(isinstance(path, str), f"{label} contains a ruleset without a path")
        archive_path = path.lstrip("/")
        require(archive_path in names, f"{label} ruleset payload is missing: {archive_path}")
        if ruleset.get("enabled") is True:
            enabled_count += 1
    payload_hashes = inspection["payload_hashes"]
    payload_sizes = inspection["payload_sizes"]
    assert isinstance(payload_hashes, dict) and isinstance(payload_sizes, dict)
    ruleset_digest = ruleset_payload_digest(payload_hashes, payload_sizes)
    require(ruleset_digest == RULESET_PAYLOAD_SHA256, f"{label} blocking ruleset payloads changed")
    return {
        "enabled_ruleset_count": enabled_count,
        "ruleset_count": len(rule_resources),
        "ruleset_payload_sha256": ruleset_digest,
    }


def validate_base_archive(raw: bytes) -> dict[str, object]:
    require(sha256_bytes(raw) == BASE_ARCHIVE_SHA256, "base uBOL ZIP SHA-256 mismatch")
    inspection = inspect_archive(raw, "base uBOL ZIP")
    names = inspection["names"]
    payload_hashes = inspection["payload_hashes"]
    selected = inspection["selected_payloads"]
    assert isinstance(names, list) and isinstance(payload_hashes, dict) and isinstance(selected, dict)
    require(len(names) == ARCHIVE_ENTRY_COUNT, "base uBOL ZIP entry count changed")
    require(
        name_inventory_digest(names) == ARCHIVE_NAME_INVENTORY_SHA256,
        "base uBOL ZIP entry inventory changed",
    )
    for module in TARGET_MODULES:
        payload = selected.get(module)
        require(isinstance(payload, bytes), f"base uBOL ZIP is missing {module}")
        require(
            sha256_bytes(payload) == BASE_MODULE_SHA256[module],
            f"base uBOL ZIP module hash mismatch: {module}",
        )
    blocking = validate_manifest_and_blocking(inspection, "base uBOL ZIP")
    inspection["blocking"] = blocking
    return inspection


def patch_destinations(patch_text: str) -> set[str]:
    destinations = set()
    for line in patch_text.splitlines():
        if not line.startswith("+++ "):
            continue
        candidate = line[4:].split("\t", 1)[0]
        require(candidate.startswith("b/"), f"unexpected diagnostics patch destination: {candidate}")
        destination = candidate[2:]
        require(
            not PurePosixPath(destination).is_absolute()
            and ".." not in PurePosixPath(destination).parts
            and "\\" not in destination,
            f"unsafe diagnostics patch destination: {destination}",
        )
        destinations.add(destination)
    return destinations


def apply_diagnostics_patch(
    patch_bytes: bytes,
    base_payloads: dict[str, bytes],
    working_directory: Path,
) -> dict[str, bytes]:
    require(sha256_bytes(patch_bytes) == PATCH_SHA256, "diagnostics patch SHA-256 mismatch")
    try:
        patch_text = patch_bytes.decode("utf-8")
    except UnicodeDecodeError as error:
        raise PreparationError(f"diagnostics patch is not UTF-8: {error}") from error
    require(
        patch_destinations(patch_text) == set(TARGET_MODULES),
        "diagnostics patch target set changed",
    )
    for module, payload in base_payloads.items():
        destination = working_directory / module
        destination.parent.mkdir(parents=True, exist_ok=True)
        destination.write_bytes(payload)
        require(
            sha256_bytes(destination.read_bytes()) == BASE_MODULE_SHA256[module],
            f"extracted base module hash mismatch: {module}",
        )
    patch_program = shutil.which("patch")
    require(patch_program is not None, "patch executable is unavailable")
    completed = subprocess.run(
        [patch_program, "-s", "-F", "0", "-V", "none", "-d", str(working_directory), "-p1"],
        input=patch_bytes,
        capture_output=True,
        check=False,
    )
    require(
        completed.returncode == 0,
        "diagnostics patch did not apply cleanly: "
        + (completed.stderr or completed.stdout).decode("utf-8", errors="replace")[:1000],
    )
    actual_files = sorted(
        path.relative_to(working_directory).as_posix()
        for path in working_directory.rglob("*")
        if path.is_file()
    )
    require(
        actual_files == sorted(TARGET_MODULES),
        f"diagnostics patch created an unexpected file set: {actual_files}",
    )
    patched = {}
    for module in TARGET_MODULES:
        payload = (working_directory / module).read_bytes()
        require(
            sha256_bytes(payload) == PATCHED_MODULE_SHA256[module],
            f"patched module hash mismatch: {module}",
        )
        patched[module] = payload
    return patched


def local_record(raw: bytes, info: zipfile.ZipInfo, label: str) -> dict[str, object]:
    offset = info.header_offset
    require(offset >= 0 and offset + LOCAL_HEADER.size <= len(raw), f"bad local header offset in {label}")
    (
        signature,
        extract_version,
        flags,
        method,
        modified_time,
        modified_date,
        crc,
        compressed_size,
        uncompressed_size,
        name_length,
        extra_length,
    ) = LOCAL_HEADER.unpack_from(raw, offset)
    require(signature == 0x04034B50, f"bad local header signature in {label}: {info.filename}")
    require(extract_version == info.extract_version, f"ZIP version mismatch in {label}: {info.filename}")
    require(flags == info.flag_bits, f"ZIP flag mismatch in {label}: {info.filename}")
    require(method == info.compress_type, f"ZIP method mismatch in {label}: {info.filename}")
    require(crc == info.CRC, f"ZIP CRC mismatch in {label}: {info.filename}")
    require(
        compressed_size == info.compress_size and uncompressed_size == info.file_size,
        f"ZIP size mismatch in {label}: {info.filename}",
    )
    name_start = offset + LOCAL_HEADER.size
    name_end = name_start + name_length
    extra_end = name_end + extra_length
    data_end = extra_end + compressed_size
    require(data_end <= len(raw), f"truncated ZIP entry in {label}: {info.filename}")
    name = raw[name_start:name_end]
    require(name == info.filename.encode("utf-8"), f"ZIP local name mismatch in {label}: {info.filename}")
    extra = raw[name_end:extra_end]
    require(extra == info.extra, f"ZIP local extra mismatch in {label}: {info.filename}")
    return {
        "compressed": raw[extra_end:data_end],
        "compressed_size": compressed_size,
        "crc": crc,
        "extract_version": extract_version,
        "extra": extra,
        "method": method,
        "modified_date": modified_date,
        "modified_time": modified_time,
        "name": name,
        "uncompressed_size": uncompressed_size,
    }


def write_hybrid_archive(
    base_raw: bytes,
    base_infos: list[zipfile.ZipInfo],
    patched_payloads: dict[str, bytes],
) -> bytes:
    output = io.BytesIO()
    central_records = []
    for info in base_infos:
        record = local_record(base_raw, info, "base uBOL ZIP")
        if info.filename in patched_payloads:
            payload = patched_payloads[info.filename]
            record.update(
                {
                    "compressed": payload,
                    "compressed_size": len(payload),
                    "crc": binascii.crc32(payload) & 0xFFFFFFFF,
                    "extract_version": 10,
                    "method": 0,
                    "uncompressed_size": len(payload),
                }
            )
        require(
            int(record["compressed_size"]) < 0xFFFFFFFF and int(record["uncompressed_size"]) < 0xFFFFFFFF,
            f"ZIP64 would be required for {info.filename}",
        )
        offset = output.tell()
        output.write(
            LOCAL_HEADER.pack(
                0x04034B50,
                int(record["extract_version"]),
                info.flag_bits,
                int(record["method"]),
                int(record["modified_time"]),
                int(record["modified_date"]),
                int(record["crc"]),
                int(record["compressed_size"]),
                int(record["uncompressed_size"]),
                len(record["name"]),
                len(record["extra"]),
            )
        )
        output.write(record["name"])
        output.write(record["extra"])
        output.write(record["compressed"])
        central_records.append((info, record, offset))
    require(len(central_records) < 0xFFFF, "too many ZIP entries")
    central_offset = output.tell()
    for info, record, offset in central_records:
        output.write(
            CENTRAL_HEADER.pack(
                0x02014B50,
                (info.create_system << 8) | info.create_version,
                int(record["extract_version"]),
                info.flag_bits,
                int(record["method"]),
                int(record["modified_time"]),
                int(record["modified_date"]),
                int(record["crc"]),
                int(record["compressed_size"]),
                int(record["uncompressed_size"]),
                len(record["name"]),
                len(record["extra"]),
                0,
                0,
                info.internal_attr,
                info.external_attr,
                offset,
            )
        )
        output.write(record["name"])
        output.write(record["extra"])
    central_size = output.tell() - central_offset
    output.write(
        END_HEADER.pack(
            0x06054B50,
            0,
            0,
            len(central_records),
            len(central_records),
            central_size,
            central_offset,
            0,
        )
    )
    result = output.getvalue()
    require(len(result) <= MAX_PACKAGE_BYTE_COUNT, "instrumented uBOL ZIP exceeds the runtime package limit")
    return result


def validate_js_diagnostic_hooks(inspection: dict[str, object]) -> dict[str, object]:
    selected = inspection["selected_payloads"]
    assert isinstance(selected, dict)
    validated = {}
    for module, required_values in JS_DIAGNOSTIC_HOOK_REQUIREMENTS.items():
        payload = selected.get(module)
        require(isinstance(payload, bytes), f"instrumented ZIP is missing {module}")
        try:
            source = payload.decode("utf-8")
        except UnicodeDecodeError as error:
            raise PreparationError(f"patched module is not UTF-8: {module}") from error
        missing = [value for value in required_values if value not in source]
        require(not missing, f"patched module omits diagnostic hooks in {module}: {missing}")
        validated[module] = len(required_values)
    return validated


def validate_prepared_archive(
    prepared_raw: bytes,
    base_raw: bytes,
    base: dict[str, object],
) -> dict[str, object]:
    require(
        sha256_bytes(prepared_raw) == PATCHED_ARCHIVE_SHA256,
        "instrumented uBOL ZIP SHA-256 mismatch; refusing non-portable output",
    )
    prepared = inspect_archive(prepared_raw, "instrumented uBOL ZIP")
    base_infos = base["infos"]
    prepared_infos = prepared["infos"]
    base_names = base["names"]
    prepared_names = prepared["names"]
    base_hashes = base["payload_hashes"]
    prepared_hashes = prepared["payload_hashes"]
    base_sizes = base["payload_sizes"]
    prepared_sizes = prepared["payload_sizes"]
    base_crcs = base["payload_crcs"]
    prepared_crcs = prepared["payload_crcs"]
    assert isinstance(base_infos, list) and isinstance(prepared_infos, list)
    assert isinstance(base_names, list) and isinstance(prepared_names, list)
    assert isinstance(base_hashes, dict) and isinstance(prepared_hashes, dict)
    assert isinstance(base_sizes, dict) and isinstance(prepared_sizes, dict)
    assert isinstance(base_crcs, dict) and isinstance(prepared_crcs, dict)
    require(prepared_names == base_names, "instrumented uBOL ZIP entry order or inventory changed")
    require(len(prepared_names) == ARCHIVE_ENTRY_COUNT, "instrumented uBOL ZIP entry count changed")
    require(
        name_inventory_digest(prepared_names) == ARCHIVE_NAME_INVENTORY_SHA256,
        "instrumented uBOL ZIP entry inventory changed",
    )
    base_info_by_name = {info.filename: info for info in base_infos}
    unchanged_entries = 0
    for info in prepared_infos:
        name = info.filename
        base_info = base_info_by_name[name]
        if name in TARGET_MODULES:
            require(info.compress_type == 0, f"patched module is not stored deterministically: {name}")
            require(
                prepared_hashes[name] == PATCHED_MODULE_SHA256[name],
                f"patched payload mismatch in instrumented ZIP: {name}",
            )
            continue
        require(info.compress_type == base_info.compress_type, f"compression changed for {name}")
        require(prepared_hashes[name] == base_hashes[name], f"payload changed for {name}")
        require(prepared_sizes[name] == base_sizes[name], f"payload size changed for {name}")
        require(prepared_crcs[name] == base_crcs[name], f"payload CRC changed for {name}")
        base_compressed = local_record(base_raw, base_info, "base uBOL ZIP")["compressed"]
        prepared_compressed = local_record(prepared_raw, info, "instrumented uBOL ZIP")["compressed"]
        require(base_compressed == prepared_compressed, f"compressed payload changed for {name}")
        unchanged_entries += 1
    require(unchanged_entries == ARCHIVE_ENTRY_COUNT - len(TARGET_MODULES), "unchanged payload count mismatch")
    blocking = validate_manifest_and_blocking(prepared, "instrumented uBOL ZIP")
    base_manifest = base["selected_payloads"]["manifest.json"]
    prepared_manifest = prepared["selected_payloads"]["manifest.json"]
    require(base_manifest == prepared_manifest, "instrumented manifest is not byte-identical")
    diagnostic_hooks = validate_js_diagnostic_hooks(prepared)
    return {
        "archive_sha256": sha256_bytes(prepared_raw),
        "archive_size": len(prepared_raw),
        "blocking": blocking,
        "entry_count": len(prepared_names),
        "js_diagnostic_hook_requirements_validated": diagnostic_hooks,
        "name_inventory_sha256": name_inventory_digest(prepared_names),
        "unchanged_compressed_payload_entries": unchanged_entries,
    }


def atomic_write(path: Path, payload: bytes) -> None:
    require(path.is_file() and not path.is_symlink(), f"refusing to replace non-regular file: {path}")
    mode = stat.S_IMODE(path.stat().st_mode)
    descriptor, temporary_name = tempfile.mkstemp(
        prefix=f".{path.name}.",
        suffix=".tmp",
        dir=path.parent,
    )
    temporary = Path(temporary_name)
    try:
        with os.fdopen(descriptor, "wb") as handle:
            handle.write(payload)
            handle.flush()
            os.fsync(handle.fileno())
        os.chmod(temporary, mode)
        os.replace(temporary, path)
    except BaseException:
        try:
            temporary.unlink()
        except OSError:
            pass
        raise


def write_new_report(path: Path, payload: bytes) -> None:
    require(path.parent.is_dir() and not path.parent.is_symlink(), "report directory is unavailable")
    if path.exists():
        require(path.is_file() and not path.is_symlink(), "report path is not a regular file")
    mode = stat.S_IMODE(path.stat().st_mode) if path.exists() else 0o644
    descriptor, temporary_name = tempfile.mkstemp(
        prefix=f".{path.name}.",
        suffix=".tmp",
        dir=path.parent,
    )
    temporary = Path(temporary_name)
    try:
        with os.fdopen(descriptor, "wb") as handle:
            handle.write(payload)
            handle.flush()
            os.fsync(handle.fileno())
        os.chmod(temporary, mode)
        os.replace(temporary, path)
    except BaseException:
        try:
            temporary.unlink()
        except OSError:
            pass
        raise


def git_output(root: Path, arguments: list[str]) -> str:
    completed = subprocess.run(
        ["git", "-C", str(root), *arguments],
        capture_output=True,
        check=False,
        text=True,
    )
    require(
        completed.returncode == 0,
        f"git {' '.join(arguments)} failed: {completed.stderr.strip()[:1000]}",
    )
    return completed.stdout


def git_name_set(root: Path, arguments: list[str]) -> set[str]:
    output = git_output(root, arguments)
    return {item for item in output.split("\0") if item}


def initial_git_state(root: Path) -> dict[str, object]:
    require((root / ".git").exists(), "git metadata is required for disposable-runner verification")
    head = git_output(root, ["rev-parse", "HEAD"]).strip()
    unstaged = git_name_set(root, ["diff", "--name-only", "-z"])
    staged = git_name_set(root, ["diff", "--cached", "--name-only", "-z"])
    require(not unstaged, f"tracked worktree must be clean before instrumentation: {sorted(unstaged)}")
    require(not staged, f"staged tracked changes are not allowed before instrumentation: {sorted(staged)}")
    return {"head_sha": head, "staged": staged, "unstaged": unstaged}


def validate_final_git_state(
    root: Path,
    initial: dict[str, object],
    expected_writes: set[str],
) -> dict[str, object]:
    head = git_output(root, ["rev-parse", "HEAD"]).strip()
    unstaged = git_name_set(root, ["diff", "--name-only", "-z"])
    staged = git_name_set(root, ["diff", "--cached", "--name-only", "-z"])
    require(head == initial["head_sha"], "HEAD moved during diagnostics preparation")
    require(unstaged == expected_writes, f"unexpected uncommitted write set: {sorted(unstaged)}")
    require(not staged, f"instrumentation writes must remain unstaged: {sorted(staged)}")
    return {
        "digest_updates_state": "uncommitted-worktree-only",
        "head_sha": head,
        "staged_write_count": 0,
        "uncommitted_write_set": sorted(unstaged),
    }


def validate_protected_files(root: Path) -> dict[str, str]:
    actual = {}
    for relative_path, expected_digest in PROTECTED_FILE_SHA256.items():
        digest = sha256_file(regular_file(root, relative_path))
        require(
            digest == expected_digest,
            f"acceptance or runtime integrity file changed: {relative_path}",
        )
        actual[relative_path] = digest
    verifier_digest = sha256_file(regular_file(root, VERIFIER_RELATIVE_PATH))
    require(
        verifier_digest == VERIFIER_ORIGINAL_SHA256,
        "bundled-extension verifier source changed before instrumentation",
    )
    actual[VERIFIER_RELATIVE_PATH] = verifier_digest
    return actual


def selected_tests_by_method(plan_path: Path) -> tuple[set[str], set[str]]:
    try:
        plan = json.loads(plan_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as error:
        raise PreparationError(f"cannot parse FloorpCI.xctestplan: {error}") from error
    selected = set()
    skipped = set()
    for target in plan.get("testTargets", []):
        selected.update(target.get("selectedTests", []))
        skipped.update(target.get("skippedTests", []))
    return selected, skipped


def validate_acceptance_wiring(root: Path) -> dict[str, object]:
    workflow_path = ".github/workflows/ci.yml"
    workflow = regular_file(root, workflow_path).read_text(encoding="utf-8")
    release_marker = "- name: Run uBlock Origin Lite release acceptance"
    require(release_marker in workflow, "release acceptance workflow step is missing")
    release_block = workflow.split(release_marker, 1)[1].split("\n      - name:", 1)[0]
    require(
        f"-only-testing:{RELEASE_ACCEPTANCE_SELECTOR}" in release_block,
        "release acceptance selector is not wired in CI",
    )
    require(
        "TEST_RUNNER_FLOORP_RUN_UBOL_DNR_DIAGNOSTICS=1" in release_block,
        "release acceptance opt-in environment is not wired in CI",
    )
    require(
        "FLOORP_UBOL_RELEASE_GATE report" in release_block,
        "release acceptance completion marker check is missing",
    )
    require(
        "FLOORP_UBOL_TEST_PACKAGE_PATH" not in release_block,
        "release acceptance workflow must use the bundled archive",
    )
    production_marker = "- name: Run uBlock Origin Lite production-host integration"
    require(production_marker in workflow, "production-host workflow step is missing")
    production_block = workflow.split(production_marker, 1)[1].split("\n      - name:", 1)[0]
    require(
        f"-only-testing:{PRODUCTION_HOST_SELECTOR}" in production_block,
        "production-host selector is not wired in CI",
    )
    require(CATALOG_SELECTOR in workflow, "catalog runtime selector is not wired in CI")

    plan_path = "firefox-ios/firefox-ios-tests/Tests/FloorpCI.xctestplan"
    selected, skipped = selected_tests_by_method(regular_file(root, plan_path))

    def plan_method(identifier: str) -> str:
        prefix = "ClientTests/"
        require(identifier.startswith(prefix), f"unexpected test selector identifier: {identifier}")
        return identifier[len(prefix):] + "()"

    selectors = {
        "catalog": plan_method(CATALOG_SELECTOR),
        "catalog_keepalive_comparison": plan_method(CATALOG_KEEPALIVE_SELECTOR),
        "production_host": plan_method(PRODUCTION_HOST_SELECTOR),
        "production_host_keepalive_comparison": plan_method(PRODUCTION_KEEPALIVE_SELECTOR),
        "release_acceptance": plan_method(RELEASE_ACCEPTANCE_SELECTOR),
    }
    for label, selector in selectors.items():
        require(selector in selected, f"{label} selector is not selected in FloorpCI.xctestplan")
        require(selector not in skipped, f"{label} selector is skipped in FloorpCI.xctestplan")

    diagnostics_test_path = (
        "firefox-ios/firefox-ios-tests/Tests/ClientTests/Coordinators/"
        "FloorpUBOLWebKitDiagnosticsTests.swift"
    )
    diagnostics_test = regular_file(root, diagnostics_test_path).read_text(encoding="utf-8")
    require(
        "func testOfficialUBOLReleaseAcceptanceGates() async throws" in diagnostics_test,
        "release acceptance test implementation is missing",
    )
    require(
        "FloorpUBOLReleaseAcceptanceSession(packageURL: packageURL)" in diagnostics_test,
        "release acceptance package session wiring is missing",
    )
    integration_test = regular_file(root, INTEGRATION_TEST_RELATIVE_PATH).read_text(encoding="utf-8")
    require(
        "func testBundledUBOLCatalogPackageIsVerifiedLoadsAndDeclaresDNRAndUI() async throws"
        in integration_test,
        "catalog runtime test implementation is missing",
    )
    require(
        "func testBundledUBOLCatalogPackageIsVerifiedLoadsAndDeclaresDNRAndUIKeepaliveComparison() async throws"
        in integration_test,
        "catalog keepalive-comparison test implementation is missing",
    )
    require(
        "func testBundledUBOLBlocksProductionHostTabsAndRendersDashboard() async throws"
        in integration_test,
        "production-host runtime test implementation is missing",
    )
    require(
        "func testBundledUBOLBlocksProductionHostTabsAndRendersDashboardKeepaliveComparison() async throws"
        in integration_test,
        "production-host keepalive-comparison test implementation is missing",
    )
    missing_helper_values = [
        value for value in SWIFT_DIAGNOSTIC_HELPER_REQUIREMENTS if value not in integration_test
    ]
    require(
        not missing_helper_values,
        f"changed Swift diagnostic helper is incomplete: {missing_helper_values}",
    )
    return {
        "catalog_keepalive_selector": CATALOG_KEEPALIVE_SELECTOR,
        "catalog_selector": CATALOG_SELECTOR,
        "production_host_keepalive_selector": PRODUCTION_KEEPALIVE_SELECTOR,
        "production_host_selector": PRODUCTION_HOST_SELECTOR,
        "release_acceptance_completion_marker": "FLOORP_UBOL_RELEASE_GATE report",
        "release_acceptance_selector": RELEASE_ACCEPTANCE_SELECTOR,
        "release_acceptance_uses_bundled_archive": True,
        "swift_diagnostic_helper_requirements_validated": len(SWIFT_DIAGNOSTIC_HELPER_REQUIREMENTS),
        "xctestplan_selectors_selected": sorted(selectors),
    }


def validate_comparison_wiring(root: Path) -> dict[str, object]:
    workflow_path = ".github/workflows/pr216-intel-comparison.yml"
    workflow = regular_file(root, workflow_path).read_text(encoding="utf-8")
    require(workflow.count(EXPECTED_INVOCATION) == 2, "comparison workflow preparation invocation count changed")
    require(workflow.count("name: PR216 Intel keepalive comparison") == 1, "comparison workflow name changed")
    require(
        workflow.count("validation/pr216-intel-ab-fa52380cab-20261227") == 1,
        "comparison workflow validation branch changed",
    )
    require(workflow.count("runs-on: macos-26-intel") == 1, "macOS 26 Intel job binding changed")
    require(workflow.count("runs-on: macos-15-intel") == 1, "macOS 15 Intel job binding changed")
    environment_entries = {
        "catalog_a": f"  CATALOG_A: {CATALOG_SELECTOR}",
        "catalog_b": f"  CATALOG_B: {CATALOG_KEEPALIVE_SELECTOR}",
        "production_a": f"  PRODUCTION_A: {PRODUCTION_HOST_SELECTOR}",
        "production_b": f"  PRODUCTION_B: {PRODUCTION_KEEPALIVE_SELECTOR}",
        "release_acceptance": f"  RELEASE_ACCEPTANCE: {RELEASE_ACCEPTANCE_SELECTOR}",
    }
    for label, entry in environment_entries.items():
        require(workflow.count(entry) == 1, f"comparison workflow selector environment changed: {label}")
    arm_commands = {
        "catalog_a": 'run_test_arm arm-a "$CATALOG_A" 0 "" 720 1',
        "catalog_b": 'run_test_arm arm-b "$CATALOG_B" 0 "" 720 0',
        "production_a": 'run_test_arm arm-a "$PRODUCTION_A" 0 "" 720 1',
        "production_b": 'run_test_arm arm-b "$PRODUCTION_B" 0 "" 720 0',
        "release_acceptance": 'run_test_arm release "$RELEASE_ACCEPTANCE" 1 "FLOORP_UBOL_RELEASE_GATE report" 720 0',
    }
    for label, command in arm_commands.items():
        require(workflow.count(command) == 2, f"comparison workflow A/B arm binding changed: {label}")
    require(workflow.count("-testPlan FloorpCI") == 4, "comparison workflow FloorpCI test-plan binding count changed")
    require("-skip-testing" not in workflow, "comparison workflow contains a test skip override")
    require(
        "FLOORP_UBOL_TEST_PACKAGE_PATH" not in workflow,
        "comparison workflow must not override the bundled package path",
    )
    require(
        workflow.count("scripts/native-webextensions/verify_bundled_extensions.py") == 2,
        "comparison workflow static verifier invocation count changed",
    )
    require(
        workflow.count("python3 -m unittest discover -s scripts/native-webextensions/tests -p 'test_*.py'") == 2,
        "comparison workflow native-webextensions test invocation count changed",
    )
    require(
        workflow.count("TEST_RUNNER_FLOORP_RUN_UBOL_DNR_DIAGNOSTICS=1") == 2,
        "comparison workflow uBOL diagnostics opt-in count changed",
    )
    require(
        workflow.count("FLOORP_UBOL_RELEASE_GATE report") == 2,
        "comparison workflow release completion marker count changed",
    )
    return {
        "ab_arm_commands_validated": len(arm_commands),
        "floorpci_test_plan_bindings": 4,
        "intel_runners": [ "macos-26-intel", "macos-15-intel" ],
        "preparation_invocations": 2,
        "release_completion_marker": "FLOORP_UBOL_RELEASE_GATE report",
        "selector_environment_entries": len(environment_entries),
        "skip_testing_present": False,
        "static_verifier_invocations": 2,
        "test_package_path_override_present": False,
    }


def digest_reference_updates(root: Path) -> tuple[dict[str, bytes], dict[str, bytes], list[dict[str, object]]]:
    originals = {}
    updates = {}
    details = []
    for relative_path, expected_count in DIGEST_REFERENCE_COUNTS.items():
        path = regular_file(root, relative_path)
        original_bytes = path.read_bytes()
        require(
            sha256_bytes(original_bytes) == PINNED_DIGEST_REFERENCE_PRE_SHA256[relative_path],
            f"pinned pre-instrumentation digest reference file changed: {relative_path}",
        )
        try:
            original_text = original_bytes.decode("utf-8")
        except UnicodeDecodeError as error:
            raise PreparationError(f"digest reference file is not UTF-8: {relative_path}") from error
        actual_count = original_text.count(BASE_ARCHIVE_SHA256)
        require(
            actual_count == expected_count,
            f"unexpected base digest reference count in {relative_path}: {actual_count}",
        )
        updated_text = original_text.replace(BASE_ARCHIVE_SHA256, PATCHED_ARCHIVE_SHA256)
        require(
            updated_text.replace(PATCHED_ARCHIVE_SHA256, BASE_ARCHIVE_SHA256) == original_text,
            f"digest replacement is not exact in {relative_path}",
        )
        if relative_path.endswith(".provenance.json"):
            before = json.loads(original_text)
            after = json.loads(updated_text)
            after_copy = copy.deepcopy(after)
            after_copy["sha256"] = BASE_ARCHIVE_SHA256
            require(after_copy == before, "provenance fields other than sha256 changed")
        updated_bytes = updated_text.encode("utf-8")
        originals[relative_path] = original_bytes
        updates[relative_path] = updated_bytes
        details.append(
            {
                "occurrences": expected_count,
                "path": relative_path,
                "post_sha256": sha256_bytes(updated_bytes),
                "pre_sha256": sha256_bytes(original_bytes),
                "replacement": "digest-literal-only",
            }
        )
    verifier_original = originals[VERIFIER_RELATIVE_PATH].decode("utf-8")
    verifier_updated = updates[VERIFIER_RELATIVE_PATH].decode("utf-8")
    require(
        verifier_updated.replace(PATCHED_ARCHIVE_SHA256, BASE_ARCHIVE_SHA256, 1) == verifier_original,
        "verifier mutation is not limited to the digest literal",
    )
    return originals, updates, details


def run_static_verifier(root: Path) -> dict[str, object]:
    command = [sys.executable, VERIFIER_RELATIVE_PATH, "."]
    completed = subprocess.run(
        command,
        cwd=root,
        capture_output=True,
        check=False,
        text=True,
        timeout=180,
    )
    require(
        completed.returncode == 0,
        "bundled-extension verifier failed after instrumentation: "
        + (completed.stderr + completed.stdout)[:2000],
    )
    return {
        "command": "python3 scripts/native-webextensions/verify_bundled_extensions.py .",
        "returncode": completed.returncode,
        "stdout": completed.stdout.strip(),
    }


def restore_originals(root: Path, originals: dict[str, bytes]) -> None:
    for relative_path, payload in reversed(list(originals.items())):
        try:
            atomic_write(repository_path(root, relative_path), payload)
        except OSError:
            pass


def parse_args(arguments: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repository-root", type=Path, required=True)
    parser.add_argument("--report", type=Path, required=True)
    return parser.parse_args(arguments)


def prepare(arguments: argparse.Namespace) -> dict[str, object]:
    root = arguments.repository_root.expanduser()
    require(root.is_dir() and not root.is_symlink(), "repository root is not a real directory")
    root = root.resolve()
    report_path = arguments.report.expanduser()

    initial_git = initial_git_state(root)
    protected_files = validate_protected_files(root)
    acceptance = validate_acceptance_wiring(root)
    acceptance["comparison_workflow"] = validate_comparison_wiring(root)

    archive_path = regular_file(root, ARCHIVE_RELATIVE_PATH)
    patch_path = regular_file(root, PATCH_RELATIVE_PATH)
    base_raw = archive_path.read_bytes()
    base = validate_base_archive(base_raw)
    selected = base["selected_payloads"]
    assert isinstance(selected, dict)
    base_module_payloads = {module: selected[module] for module in TARGET_MODULES}

    with tempfile.TemporaryDirectory(prefix="pr216-ubol-diagnostics-") as temporary:
        patched_payloads = apply_diagnostics_patch(
            patch_path.read_bytes(),
            base_module_payloads,
            Path(temporary),
        )

    base_infos = base["infos"]
    assert isinstance(base_infos, list)
    prepared_raw = write_hybrid_archive(base_raw, base_infos, patched_payloads)
    archive_result = validate_prepared_archive(prepared_raw, base_raw, base)

    text_originals, text_updates, digest_details = digest_reference_updates(root)
    all_originals = {ARCHIVE_RELATIVE_PATH: base_raw, **text_originals}
    expected_writes = {ARCHIVE_RELATIVE_PATH, *DIGEST_REFERENCE_COUNTS}
    writes_started = False
    try:
        writes_started = True
        atomic_write(archive_path, prepared_raw)
        for relative_path, payload in text_updates.items():
            atomic_write(repository_path(root, relative_path), payload)

        verifier = run_static_verifier(root)
        git_result = validate_final_git_state(root, initial_git, expected_writes)
        report = {
            "acceptance_integrity": acceptance,
            "archive": archive_result,
            "digest_references": digest_details,
            "diagnostics": {
                "changed_modules": sorted(TARGET_MODULES),
                "patch_path": PATCH_RELATIVE_PATH,
                "patch_sha256": PATCH_SHA256,
                "patched_module_sha256": PATCHED_MODULE_SHA256,
                "portable_zip_construction": (
                    "unmodified compressed entry streams copied byte-for-byte; "
                    "patched modules stored without compression"
                ),
            },
            "git": git_result,
            "input": {
                "base_archive_sha256": BASE_ARCHIVE_SHA256,
                "base_module_sha256": BASE_MODULE_SHA256,
                "manifest_sha256": MANIFEST_SHA256,
            },
            "integrity": {
                "protected_files_sha256": protected_files,
                "static_verifier": verifier,
                "verifier_digest_reference_only": True,
                "verification_logic_changed": False,
            },
            "invocation": EXPECTED_INVOCATION,
            "output": {
                "archive_path": ARCHIVE_RELATIVE_PATH,
                "archive_sha256": PATCHED_ARCHIVE_SHA256,
            },
            "status": "prepared",
        }
        write_new_report(
            report_path,
            (json.dumps(report, indent=2, sort_keys=True) + "\n").encode("utf-8"),
        )
        return report
    except BaseException:
        if writes_started:
            restore_originals(root, all_originals)
        raise


def main(arguments: list[str] | None = None) -> int:
    args = parse_args(arguments)
    try:
        report = prepare(args)
    except (OSError, PreparationError, json.JSONDecodeError, subprocess.SubprocessError) as error:
        print(f"pr216 diagnostics preparation rejected: {error}", file=sys.stderr)
        return 2
    print(json.dumps({"status": report["status"], "archive_sha256": PATCHED_ARCHIVE_SHA256}, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
