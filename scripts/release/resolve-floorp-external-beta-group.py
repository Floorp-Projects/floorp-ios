#!/usr/bin/env python3
"""Resolve the existing external TestFlight group behind Floorp's public link."""

import argparse
import hashlib
import json
import re
import subprocess
import sys
import tempfile
import urllib.parse
from pathlib import Path


PUBLIC_LINK_PATTERN = re.compile(
    r"^https://testflight\.apple\.com/join/([A-Za-z0-9]+)$"
)


def canonical_sha256(value):
    encoded = json.dumps(
        value, ensure_ascii=False, separators=(",", ":"), sort_keys=True
    ).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


def require(condition, message):
    if not condition:
        raise ValueError(message)


def validate_app(response, expected_app_id, expected_bundle_id):
    require(isinstance(response, dict), "app response is not a JSON object")
    data = response.get("data")
    require(isinstance(data, dict), "app response does not contain one resource")
    require(data.get("type") == "apps", "app response resource type is not apps")
    require(data.get("id") == expected_app_id, "app response does not match the pinned app")
    attributes = data.get("attributes")
    require(isinstance(attributes, dict), "app response attributes are malformed")
    require(
        attributes.get("bundleId") == expected_bundle_id,
        "app response bundle ID does not match the pinned bundle ID",
    )
    return {"id": expected_app_id, "bundle_id": expected_bundle_id}


def validate_group_row(row, expected_app_id, expected_public_link):
    require(isinstance(row, dict), "beta group row is malformed")
    require(row.get("type") == "betaGroups", "beta group row has the wrong resource type")
    group_id = row.get("id")
    require(isinstance(group_id, str) and bool(group_id), "beta group ID is missing")
    attributes = row.get("attributes")
    require(isinstance(attributes, dict), "beta group attributes are malformed")
    require(attributes.get("isInternalGroup") is False, "matched beta group is internal")
    require(attributes.get("publicLinkEnabled") is True, "matched beta group public link is disabled")
    require(
        attributes.get("publicLink") == expected_public_link,
        "matched beta group public link URL does not exactly match",
    )
    link_match = PUBLIC_LINK_PATTERN.fullmatch(expected_public_link)
    require(
        link_match is not None
        and attributes.get("publicLinkId") == link_match.group(1),
        "matched beta group public link ID does not exactly match",
    )
    relationships = row.get("relationships")
    require(isinstance(relationships, dict), "beta group relationships are malformed")
    app_linkage = relationships.get("app", {}).get("data")
    require(
        app_linkage == {"type": "apps", "id": expected_app_id},
        "matched beta group is not attached to the pinned app",
    )
    for field in ("publicLinkLimitEnabled", "hasAccessToAllBuilds"):
        require(
            isinstance(attributes.get(field), bool),
            f"matched beta group {field} is missing or malformed",
        )
    if attributes["publicLinkLimitEnabled"]:
        require(
            isinstance(attributes.get("publicLinkLimit"), int)
            and 1 <= attributes["publicLinkLimit"] <= 10000,
            "matched beta group public link limit is malformed",
        )
    name = attributes.get("name")
    require(isinstance(name, str) and bool(name.strip()), "matched beta group name is missing")
    return {
        "id": group_id,
        "name": name,
        "public_link": attributes["publicLink"],
        "public_link_enabled": True,
        "public_link_limit_enabled": attributes.get("publicLinkLimitEnabled"),
        "public_link_limit": attributes.get("publicLinkLimit"),
        "has_access_to_all_builds": attributes.get("hasAccessToAllBuilds"),
    }


def select_group(groups_response, expected_app_id, expected_public_link):
    require(isinstance(groups_response, dict), "beta groups response is not a JSON object")
    links = groups_response.get("links") or {}
    require(not links.get("next"), "beta groups response is paginated; refusing partial selection")
    rows = groups_response.get("data")
    require(isinstance(rows, list), "beta groups response does not contain a data array")
    match = PUBLIC_LINK_PATTERN.fullmatch(expected_public_link)
    require(match is not None, "expected public link is not a canonical TestFlight join URL")
    public_link_id = match.group(1)
    ids = []
    matching_rows = []
    for row in rows:
        if not isinstance(row, dict):
            raise ValueError("beta groups response contains a malformed row")
        row_id = row.get("id")
        if isinstance(row_id, str):
            ids.append(row_id)
        attributes = row.get("attributes") or {}
        if (
            attributes.get("publicLinkId") == public_link_id
            or attributes.get("publicLink") == expected_public_link
        ):
            matching_rows.append(row)
    require(len(ids) == len(set(ids)), "beta groups response contains duplicate resource IDs")
    require(
        len(matching_rows) == 1,
        f"expected exactly one external beta group for public link ID {public_link_id}, found {len(matching_rows)}",
    )
    group = validate_group_row(matching_rows[0], expected_app_id, expected_public_link)
    group["public_link_id"] = public_link_id
    return group


def client_get(client, path, output):
    subprocess.run(
        [sys.executable, str(client), "get", path, "--output", str(output)],
        check=True,
    )
    return json.loads(output.read_text(encoding="utf-8"))


def resolve(client, app_id, bundle_id, public_link):
    app_path = f"/v1/apps/{app_id}"
    query = urllib.parse.urlencode(
        {
            "filter[app]": app_id,
            "filter[isInternalGroup]": "false",
            "fields[betaGroups]": (
                "name,isInternalGroup,publicLinkEnabled,publicLinkId,publicLink,"
                "publicLinkLimitEnabled,publicLinkLimit,hasAccessToAllBuilds,app"
            ),
            "limit": "200",
        }
    )
    groups_path = f"/v1/betaGroups?{query}"
    with tempfile.TemporaryDirectory() as temporary:
        root = Path(temporary)
        app_response = client_get(client, app_path, root / "app.json")
        groups_response = client_get(client, groups_path, root / "groups.json")
    app = validate_app(app_response, app_id, bundle_id)
    group = select_group(groups_response, app_id, public_link)
    return {
        "schema_version": 1,
        "app": app,
        "external_group": group,
        "public_link": public_link,
        "state_sha256": {
            "app": canonical_sha256(app_response),
            "betaGroups": canonical_sha256(groups_response),
        },
    }


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--client", required=True, type=Path)
    parser.add_argument("--app-id", required=True)
    parser.add_argument("--expected-bundle-id", required=True)
    parser.add_argument("--expected-public-link", required=True)
    parser.add_argument("--output", required=True, type=Path)
    args = parser.parse_args(argv)

    try:
        result = resolve(
            args.client,
            args.app_id,
            args.expected_bundle_id,
            args.expected_public_link,
        )
        args.output.write_text(
            json.dumps(result, indent=2, sort_keys=True) + "\n", encoding="utf-8"
        )
        print(result["external_group"]["id"])
        return 0
    except (OSError, ValueError, json.JSONDecodeError, subprocess.CalledProcessError) as error:
        print(f"ERROR: {error}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
