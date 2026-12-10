#!/usr/bin/env python3
"""Checks that crate.from_cargo rejects a Cargo.lock that is missing a dependency."""

from __future__ import annotations

import os
import pathlib
import shutil
import subprocess
import tempfile
import textwrap
import unittest


class StaleLockfileTest(unittest.TestCase):
    def test_dependency_missing_from_lockfile(self) -> None:
        bazel = shutil.which("bazel")
        self.assertIsNotNone(bazel, "The stale lockfile test requires bazel on PATH")

        rules_rs_root = pathlib.Path(__file__).resolve().parent.parent
        self.assertTrue(
            (rules_rs_root / "rs" / "extensions.bzl").is_file(),
            f"Could not locate the rules_rs source checkout at {rules_rs_root}",
        )
        bazel_environment = dict(os.environ)
        # Nested Bazel must use the normal Bazel cache rather than TEST_TMPDIR.
        bazel_environment.pop("TEST_TMPDIR", None)
        if os.name == "posix":
            import pwd

            bazel_environment["HOME"] = pwd.getpwuid(os.getuid()).pw_dir

        with tempfile.TemporaryDirectory(prefix="rs-stale-lock-") as temporary_directory:
            temporary_root = pathlib.Path(temporary_directory)
            workspace = temporary_root / "workspace"
            files = {
                # `itoa` was added to Cargo.toml after Cargo.lock was generated.
                "Cargo.toml": """\
                    [package]
                    name = "app"
                    version = "0.1.0"
                    edition = "2021"

                    [dependencies]
                    itoa = "1"
                    """,
                "Cargo.lock": """\
                    version = 4

                    [[package]]
                    name = "app"
                    version = "0.1.0"
                    """,
                "src/lib.rs": "",
                "BUILD.bazel": """\
                    load("@stale_lockfile//app:data.bzl", "all_crate_deps")

                    filegroup(
                        name = "deps",
                        srcs = all_crate_deps(normal = True),
                    )
                    """,
                "MODULE.bazel": f"""\
                    module(name = "stale_lockfile_test")

                    bazel_dep(name = "rules_rs", version = "0.0.0")
                    local_path_override(
                        module_name = "rules_rs",
                        path = {str(rules_rs_root)!r},
                    )

                    crate = use_extension("@rules_rs//rs:extensions.bzl", "crate")
                    crate.from_cargo(
                        name = "stale_lockfile",
                        cargo_lock = "//:Cargo.lock",
                        cargo_toml = "//:Cargo.toml",
                        incompatible_no_root_alias_targets = True,
                        incompatible_no_root_crate_data = True,
                        platform_triples = ["x86_64-unknown-linux-gnu"],
                    )
                    use_repo(crate, "stale_lockfile")
                    """,
            }
            for name, content in files.items():
                path = workspace / name
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text(textwrap.dedent(content))

            result = subprocess.run(
                [
                    bazel,
                    "--ignore_all_rc_files",
                    "--batch",
                    f"--output_base={temporary_root / 'bazel'}",
                    "query",
                    "--lockfile_mode=off",
                    "labels(srcs, //:deps)",
                ],
                cwd=workspace,
                check=False,
                capture_output=True,
                text=True,
                timeout=120,
                env=bazel_environment,
            )

        self.assertNotEqual(
            result.returncode,
            0,
            "Bazel accepted a Cargo.lock without itoa and dropped the dependency\n"
            f"stdout:\n{result.stdout}\nstderr:\n{result.stderr}",
        )
        self.assertIn(
            "Cargo.lock out of sync: app depends on itoa but Cargo.lock does not "
            "list it as a dependency of app",
            result.stderr,
        )
        self.assertIn("cargo update --workspace", result.stderr)


if __name__ == "__main__":
    unittest.main()
