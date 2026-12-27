"""Tests for existing external TestFlight group resolution."""

import importlib.util
import unittest
from pathlib import Path


MODULE_PATH = Path(__file__).parent.parent / "resolve-floorp-external-beta-group.py"
spec = importlib.util.spec_from_file_location("resolve_external_beta_group", MODULE_PATH)
resolver = importlib.util.module_from_spec(spec)
spec.loader.exec_module(resolver)

APP_ID = "6796708699"
BUNDLE_ID = "app.floorp.Floorp"
PUBLIC_LINK_ID = "gW81VhH9"
PUBLIC_LINK = f"https://testflight.apple.com/join/{PUBLIC_LINK_ID}"
GROUP_ID = "group-1"


def app_response(bundle_id=BUNDLE_ID):
    return {
        "data": {
            "type": "apps",
            "id": APP_ID,
            "attributes": {"bundleId": bundle_id},
        }
    }


def group_row(**overrides):
    attributes = {
        "name": "Public Beta",
        "isInternalGroup": False,
        "publicLinkEnabled": True,
        "publicLinkId": PUBLIC_LINK_ID,
        "publicLink": PUBLIC_LINK,
        "publicLinkLimitEnabled": False,
        "publicLinkLimit": None,
        "hasAccessToAllBuilds": False,
    }
    row = {
        "type": "betaGroups",
        "id": GROUP_ID,
        "attributes": attributes,
        "relationships": {
            "app": {"data": {"type": "apps", "id": APP_ID}},
        },
    }
    for key, value in overrides.items():
        if key == "attributes":
            row["attributes"].update(value)
        elif key == "relationships":
            row["relationships"].update(value)
        else:
            row[key] = value
    return row


def groups_response(rows, next_link=None):
    response = {"data": rows, "links": {}}
    if next_link is not None:
        response["links"]["next"] = next_link
    return response


class ExternalBetaGroupResolutionTests(unittest.TestCase):
    def test_selects_exact_existing_public_link_group(self):
        group = resolver.select_group(
            groups_response([group_row()]), APP_ID, PUBLIC_LINK
        )
        self.assertEqual(group["id"], GROUP_ID)
        self.assertEqual(group["name"], "Public Beta")
        self.assertEqual(group["public_link"], PUBLIC_LINK)
        self.assertEqual(group["public_link_id"], PUBLIC_LINK_ID)
        self.assertFalse(group["has_access_to_all_builds"])

    def test_app_identity_and_bundle_id_are_validated(self):
        app = resolver.validate_app(app_response(), APP_ID, BUNDLE_ID)
        self.assertEqual(app, {"id": APP_ID, "bundle_id": BUNDLE_ID})
        with self.assertRaisesRegex(ValueError, "bundle ID"):
            resolver.validate_app(app_response("wrong.bundle"), APP_ID, BUNDLE_ID)

    def test_rejects_zero_and_duplicate_public_link_matches(self):
        other = group_row(
            id="group-2",
            attributes={"publicLinkId": "other", "publicLink": "https://testflight.apple.com/join/other"},
        )
        with self.assertRaisesRegex(ValueError, "found 0"):
            resolver.select_group(groups_response([other]), APP_ID, PUBLIC_LINK)
        duplicate = group_row(id="group-2")
        with self.assertRaisesRegex(ValueError, "found 2"):
            resolver.select_group(groups_response([group_row(), duplicate]), APP_ID, PUBLIC_LINK)

    def test_rejects_pagination_and_duplicate_resource_ids(self):
        with self.assertRaisesRegex(ValueError, "paginated"):
            resolver.select_group(
                groups_response([group_row()], next_link="next"), APP_ID, PUBLIC_LINK
            )
        rows = [group_row(), group_row(attributes={"publicLinkId": "other", "publicLink": "other"})]
        with self.assertRaisesRegex(ValueError, "duplicate resource IDs"):
            resolver.select_group(groups_response(rows), APP_ID, PUBLIC_LINK)

    def test_rejects_internal_disabled_or_wrong_app_group(self):
        cases = [
            ({"isInternalGroup": True}, "internal"),
            ({"publicLinkEnabled": False}, "disabled"),
            ({"publicLink": PUBLIC_LINK + "/"}, "exactly match"),
            ({"publicLinkId": "wrong"}, "ID does not exactly match"),
            ({"publicLinkLimitEnabled": None}, "publicLinkLimitEnabled"),
            ({"hasAccessToAllBuilds": None}, "hasAccessToAllBuilds"),
            (
                {"publicLinkLimitEnabled": True, "publicLinkLimit": 10001},
                "public link limit",
            ),
        ]
        for attributes, message in cases:
            with self.subTest(message=message):
                with self.assertRaisesRegex(ValueError, message):
                    resolver.select_group(
                        groups_response([group_row(attributes=attributes)]),
                        APP_ID,
                        PUBLIC_LINK,
                    )
        wrong_app = group_row(
            relationships={"app": {"data": {"type": "apps", "id": "wrong-app"}}}
        )
        with self.assertRaisesRegex(ValueError, "pinned app"):
            resolver.select_group(groups_response([wrong_app]), APP_ID, PUBLIC_LINK)

    def test_rejects_noncanonical_expected_public_link(self):
        with self.assertRaisesRegex(ValueError, "canonical"):
            resolver.select_group(groups_response([group_row()]), APP_ID, "not-a-url")


if __name__ == "__main__":
    unittest.main()
