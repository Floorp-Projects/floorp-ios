"""Architecture-specific Node pins for the generated-source staging contract."""

import importlib.util
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch


SPEC = importlib.util.spec_from_file_location(
    "source_preparer", Path(__file__).resolve().parents[1]
    / "prepare-floorp-ios-source-snapshot.py"
)
PREPARER = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(PREPARER)


class PinnedNodeTests(unittest.TestCase):
    def test_official_archive_selection(self):
        expected = {
            "arm64": ("arm64", "eb02f7fab96d3d67de40c5ec8566096fcb4c2026728787683ae5a97eb612b941"),
            "x86_64": ("x64", "6fb20fceacbb157c2f95825b80df4a454a0f6d81cdcd7bb81eeae9147e0e76ec"),
        }
        for machine, (arch, digest) in expected.items():
            with self.subTest(machine=machine):
                name = f"node-v24.18.1-darwin-{arch}.tar.gz"
                self.assertEqual(
                    PREPARER.pinned_node_archive("Darwin", machine),
                    {
                        "name": name,
                        "url": f"https://nodejs.org/download/release/v24.18.1/{name}",
                        "sha256": digest,
                    },
                )

    def test_unsupported_hosts_rejected_before_download(self):
        for system, machine in (("Linux", "x86_64"), ("Windows", "arm64"),
                                ("Darwin", "i386"), ("Darwin", "aarch64")):
            with self.subTest(system=system, machine=machine):
                with (
                    patch.object(PREPARER.os, "uname", create=True,
                                 return_value=SimpleNamespace(sysname=system, machine=machine)),
                    patch.object(PREPARER, "run") as download,
                ):
                    with self.assertRaisesRegex(PREPARER.PreparationError, "requires macOS"):
                        PREPARER.install_pinned_node(Path("unused"), {})
                    download.assert_not_called()

    def test_other_architecture_digest_rejected_before_extraction(self):
        for machine, other in (("x86_64", "arm64"), ("arm64", "x86_64")):
            with self.subTest(machine=machine):
                pin = PREPARER.pinned_node_archive("Darwin", machine)
                wrong = PREPARER.pinned_node_archive("Darwin", other)["sha256"]
                with (
                    patch.object(PREPARER.os, "uname", create=True,
                                 return_value=SimpleNamespace(sysname="Darwin", machine=machine)),
                    patch.object(PREPARER, "run") as download,
                    patch.object(PREPARER, "sha256_file", return_value=wrong),
                    patch.object(PREPARER.tarfile, "open") as extraction,
                ):
                    with self.assertRaisesRegex(PREPARER.PreparationError, "SHA-256 mismatch"):
                        PREPARER.install_pinned_node(Path("unused"), {})
                    command = download.call_args.args[0]
                    self.assertIn(pin["url"], command)
                    self.assertEqual(command[command.index("--output") + 1], str(Path("unused") / pin["name"]))
                    extraction.assert_not_called()


if __name__ == "__main__":
    unittest.main()
