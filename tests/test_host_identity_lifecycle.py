import importlib.util
import os
from pathlib import Path
import shlex
import shutil
import subprocess
import tempfile
import unittest
from unittest.mock import patch


SCRIPT = Path(__file__).parents[1] / "scripts" / "host-identity-lifecycle.py"
spec = importlib.util.spec_from_file_location("host_identity_lifecycle", SCRIPT)
lifecycle = importlib.util.module_from_spec(spec)
assert spec.loader is not None
spec.loader.exec_module(lifecycle)


class HostIdentityLifecycleTests(unittest.TestCase):
    def fake_remote_env(self, root, fail_second_stat=False):
        fake_bin = root / "bin"
        fake_bin.mkdir(exist_ok=True)
        stat = fake_bin / "stat"
        if fail_second_stat:
            counter = root / "stat-counter"
            stat.write_text(
                "#!/bin/sh\n"
                f"counter={shlex.quote(str(counter))}\n"
                "n=0\n"
                "if [ -f \"$counter\" ]; then n=$(cat \"$counter\"); fi\n"
                "n=$((n + 1))\n"
                "printf '%s\n' \"$n\" > \"$counter\"\n"
                "if [ \"$n\" -eq 2 ]; then printf '0:0:644\n'; "
                "else printf '0:0:600\n'; fi\n"
            )
        else:
            stat.write_text("#!/bin/sh\nprintf '0:0:600\n'\n")
        stat.chmod(0o755)
        env = os.environ.copy()
        env["PATH"] = str(fake_bin) + os.pathsep + env.get("PATH", "")
        return env

    def run_remote_script(self, script, destination, *args, input_bytes=b"", env=None):
        return subprocess.run(
            ["sh", "-c", script, "sh", str(destination), *args],
            input=input_bytes,
            capture_output=True,
            check=False,
            env=env,
        )

    def update_script_for(self, root):
        run_dir = root / "run"
        run_dir.mkdir(exist_ok=True)
        script = lifecycle.UPDATE_SCRIPT.replace(
            "/run/nixos-host-key-update", str(run_dir / "host-key-update")
        )
        return script.replace(
            "/run/nixos-host-key-lifecycle", str(run_dir / "host-key-lifecycle")
        )

    def install_script_for(self, root):
        run_dir = root / "run"
        run_dir.mkdir(exist_ok=True)
        return lifecycle.INSTALL_SCRIPT.replace(
            "/run/nixos-host-key-lifecycle", str(run_dir / "host-key-lifecycle")
        )

    def remove_script_for(self, root):
        run_dir = root / "run"
        run_dir.mkdir(exist_ok=True)
        return lifecycle.REMOVE_SCRIPT.replace(
            "/run/nixos-host-key-lifecycle", str(run_dir / "host-key-lifecycle")
        )

    def onboard_script_for(self, root):
        run_dir = root / "run"
        run_dir.mkdir(exist_ok=True)
        script = lifecycle.ONBOARD_SCRIPT.replace(
            "/run/nixos-host-onboard", str(run_dir / "host-onboard")
        )
        return script.replace(
            "/run/nixos-host-key-lifecycle", str(run_dir / "host-key-lifecycle")
        )

    def test_target_and_host_validation(self):
        self.assertEqual(lifecycle.validate_host("agent-rowan"), "agent-rowan")
        self.assertEqual(
            lifecycle.validate_target("rowan@agent-rowan.tailnet.ts.net"),
            "rowan@agent-rowan.tailnet.ts.net",
        )
        for host in ("../other", "Agent", "host name"):
            with self.subTest(host=host), self.assertRaises(lifecycle.LifecycleError):
                lifecycle.validate_host(host)
        for target in ("host", "user@host;touch /tmp/pwned", "user@host/path"):
            with self.subTest(target=target), self.assertRaises(lifecycle.LifecycleError):
                lifecycle.validate_target(target)

    def test_only_supported_destinations(self):
        self.assertEqual(
            lifecycle.destination(False), "/etc/ssh/ssh_host_ed25519_key"
        )
        self.assertEqual(
            lifecycle.destination(True), "/persist/etc/ssh/ssh_host_ed25519_key"
        )
        with self.assertRaises(lifecycle.LifecycleError):
            lifecycle.remote_command(lifecycle.VERIFY_SCRIPT, "/tmp/key", "a" * 64)

    def test_remote_command_quotes_script_and_restricts_destination(self):
        digest = "a" * 64
        command = lifecycle.remote_command(
            lifecycle.INSTALL_SCRIPT,
            lifecycle.destination(False),
            digest,
        )
        parts = shlex.split(command)
        self.assertEqual(parts[:4], ["sudo", "-n", "sh", "-c"])
        self.assertEqual(parts[4], lifecycle.INSTALL_SCRIPT)
        self.assertEqual(
            parts[5:],
            ["sh", lifecycle.destination(False), digest],
        )

    def test_install_streams_private_key_only_on_stdin(self):
        with tempfile.TemporaryDirectory() as directory:
            key_path = Path(directory) / "ssh_host_ed25519_key"
            synthetic_key = b"synthetic-test-key-never-a-real-credential\n"
            key_path.write_bytes(synthetic_key)
            key_path.chmod(0o600)
            calls = {}

            def fake_run(args, **kwargs):
                calls["args"] = args
                calls["stdin"] = kwargs["stdin"].read()
                calls["kwargs"] = kwargs
                return subprocess.CompletedProcess(args, 0, b"installed\n", b"")

            with patch.object(lifecycle.subprocess, "run", side_effect=fake_run):
                result = lifecycle.run_remote_install(
                    key_path,
                    "rowan@agent-rowan",
                    lifecycle.destination(False),
                )

            self.assertEqual(result, "installed")
            self.assertEqual(calls["stdin"], synthetic_key)
            self.assertNotIn(synthetic_key.decode().strip(), " ".join(calls["args"]))
            self.assertEqual(
                calls["args"][:3], ["tailscale", "ssh", "rowan@agent-rowan"]
            )
            self.assertIn("sudo -n sh -c", calls["args"][3])
            self.assertIn("Refusing to replace", calls["args"][3])
            self.assertNotIn("input", calls["kwargs"])

    def test_verify_uses_no_stdin_and_only_reports_verified(self):
        with tempfile.TemporaryDirectory() as directory:
            key_path = Path(directory) / "ssh_host_ed25519_key"
            key_path.write_bytes(b"synthetic-test-key\n")
            key_path.chmod(0o600)
            calls = {}

            def fake_run(args, **kwargs):
                calls["args"] = args
                calls["kwargs"] = kwargs
                return subprocess.CompletedProcess(args, 0, b"verified\n", b"")

            with patch.object(lifecycle.subprocess, "run", side_effect=fake_run):
                lifecycle.run_remote_verify(
                    key_path,
                    "mara@agent-mara",
                    lifecycle.destination(True),
                )

            self.assertIs(calls["kwargs"]["stdin"], subprocess.DEVNULL)
            self.assertIn("/persist/etc/ssh/ssh_host_ed25519_key", calls["args"][3])
            self.assertIn("sudo -n sh -c", calls["args"][3])

    def test_install_rejects_insecure_staged_key_permissions(self):
        with tempfile.TemporaryDirectory() as directory:
            key_path = Path(directory) / "key"
            key_path.write_bytes(b"synthetic-test-key\n")
            key_path.chmod(0o644)
            with self.assertRaises(lifecycle.LifecycleError):
                lifecycle.run_remote_install(
                    key_path,
                    "rowan@agent-rowan",
                    lifecycle.destination(False),
                )

    def test_onboard_streams_replacement_key_only_on_stdin(self):
        with tempfile.TemporaryDirectory() as directory:
            key_path = Path(directory) / "managed-key"
            key_bytes = b"new synthetic host identity\n"
            key_path.write_bytes(key_bytes)
            key_path.chmod(0o600)
            calls = {}

            def fake_run(args, **kwargs):
                calls["args"] = args
                calls["stdin"] = kwargs["stdin"].read()
                return subprocess.CompletedProcess(args, 0, b"onboarded\n", b"")

            with patch.object(lifecycle.subprocess, "run", side_effect=fake_run):
                result = lifecycle.run_remote_onboard(
                    key_path,
                    "rowan@agent-rowan",
                    lifecycle.destination(False),
                )

            self.assertEqual(result, "onboarded")
            self.assertEqual(calls["stdin"], key_bytes)
            self.assertNotIn(key_bytes.decode().strip(), " ".join(calls["args"]))
            self.assertIn(lifecycle.sha256_file(key_path), calls["args"][3])
            self.assertIn("No existing regular host key to onboard", calls["args"][3])

    def test_update_streams_new_key_and_conditions_replacement_on_old_hash(self):
        with tempfile.TemporaryDirectory() as directory:
            old_key = Path(directory) / "old"
            new_key = Path(directory) / "new"
            old_bytes = b"old synthetic key\n"
            new_bytes = b"new synthetic key\n"
            old_key.write_bytes(old_bytes)
            new_key.write_bytes(new_bytes)
            old_key.chmod(0o600)
            new_key.chmod(0o600)
            calls = {}

            def fake_run(args, **kwargs):
                calls["args"] = args
                calls["stdin"] = kwargs["stdin"].read()
                calls["kwargs"] = kwargs
                return subprocess.CompletedProcess(args, 0, b"updated\n", b"")

            with patch.object(lifecycle.subprocess, "run", side_effect=fake_run):
                result = lifecycle.run_remote_update(
                    old_key,
                    new_key,
                    "rowan@agent-rowan",
                    lifecycle.destination(False),
                )

            self.assertEqual(result, "updated")
            self.assertEqual(calls["stdin"], new_bytes)
            command = calls["args"][3]
            self.assertIn(lifecycle.sha256_file(old_key), command)
            self.assertIn(lifecycle.sha256_file(new_key), command)
            self.assertIn("Refusing to replace an unexpected host key", command)
            self.assertNotIn(new_bytes.decode().strip(), " ".join(calls["args"]))

    def test_install_remote_script_installs_empty_path_and_refuses_other_key(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            dest = root / "ssh_host_ed25519_key"
            managed = b"synthetic nix-keys identity\n"
            other = b"different synthetic key\n"
            key = root / "managed"
            key.write_bytes(managed)
            key.chmod(0o600)
            script = self.install_script_for(root)
            env = self.fake_remote_env(root)
            digest = lifecycle.sha256_file(key)

            result = self.run_remote_script(
                script, dest, digest, input_bytes=managed, env=env
            )
            self.assertEqual(result.returncode, 0, result.stderr.decode())
            self.assertIn(b"installed", result.stdout)
            self.assertEqual(dest.read_bytes(), managed)

            result = self.run_remote_script(
                script, dest, digest, input_bytes=managed, env=env
            )
            self.assertEqual(result.returncode, 0, result.stderr.decode())
            self.assertIn(b"already-installed", result.stdout)

            dest.write_bytes(other)
            dest.chmod(0o600)
            result = self.run_remote_script(
                script, dest, digest, input_bytes=managed, env=env
            )
            self.assertNotEqual(result.returncode, 0)
            self.assertIn(b"Refusing to replace a different existing host key", result.stderr)
            self.assertEqual(dest.read_bytes(), other)

    def test_onboard_remote_script_replaces_generated_key_and_is_idempotent(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            dest = root / "ssh_host_ed25519_key"
            generated = b"synthetic auto-generated key\n"
            managed = b"synthetic nix-keys identity\n"
            key = root / "managed"
            key.write_bytes(managed)
            key.chmod(0o600)
            dest.write_bytes(generated)
            dest.chmod(0o600)
            script = self.onboard_script_for(root)
            env = self.fake_remote_env(root)
            digest = lifecycle.sha256_file(key)

            result = self.run_remote_script(
                script, dest, digest, input_bytes=managed, env=env
            )
            self.assertEqual(result.returncode, 0, result.stderr.decode())
            self.assertIn(b"onboarded", result.stdout)
            self.assertEqual(dest.read_bytes(), managed)
            self.assertEqual(list((root / "run").iterdir()), [])

            result = self.run_remote_script(
                script, dest, digest, input_bytes=managed, env=env
            )
            self.assertEqual(result.returncode, 0, result.stderr.decode())
            self.assertIn(b"already-onboarded", result.stdout)

    def test_onboard_remote_script_rolls_back_on_final_check_failure(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            dest = root / "ssh_host_ed25519_key"
            generated = b"synthetic auto-generated key\n"
            managed = b"synthetic nix-keys identity\n"
            key = root / "managed"
            key.write_bytes(managed)
            key.chmod(0o600)
            dest.write_bytes(generated)
            dest.chmod(0o600)

            result = self.run_remote_script(
                self.onboard_script_for(root),
                dest,
                lifecycle.sha256_file(key),
                input_bytes=managed,
                env=self.fake_remote_env(root, fail_second_stat=True),
            )
            self.assertNotEqual(result.returncode, 0)
            self.assertIn(b"restored the original key", result.stderr)
            self.assertEqual(dest.read_bytes(), generated)
            self.assertEqual(list((root / "run").iterdir()), [])

    def test_onboard_remote_script_requires_an_existing_regular_key(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            dest = root / "ssh_host_ed25519_key"
            managed = b"synthetic nix-keys identity\n"
            key = root / "managed"
            key.write_bytes(managed)
            key.chmod(0o600)
            script = self.onboard_script_for(root)
            env = self.fake_remote_env(root)

            result = self.run_remote_script(
                script,
                dest,
                lifecycle.sha256_file(key),
                input_bytes=managed,
                env=env,
            )
            self.assertNotEqual(result.returncode, 0)
            self.assertIn(b"use install", result.stderr)
            self.assertFalse(dest.exists())

            referent = root / "referent"
            referent.write_bytes(b"synthetic key\n")
            referent.chmod(0o600)
            dest.symlink_to(referent)
            result = self.run_remote_script(
                script,
                dest,
                lifecycle.sha256_file(key),
                input_bytes=managed,
                env=env,
            )
            self.assertNotEqual(result.returncode, 0)
            self.assertTrue(dest.is_symlink())
            self.assertEqual(referent.read_bytes(), b"synthetic key\n")

            dest.unlink()
            dest.write_bytes(b"generated but insecure synthetic key\n")
            dest.chmod(0o600)
            wrong_mode_env = self.fake_remote_env(root)
            stat = Path(wrong_mode_env["PATH"].split(os.pathsep)[0]) / "stat"
            stat.write_text("#!/bin/sh\nprintf '0:0:644\n'\n")
            stat.chmod(0o755)
            result = self.run_remote_script(
                script,
                dest,
                lifecycle.sha256_file(key),
                input_bytes=managed,
                env=wrong_mode_env,
            )
            self.assertNotEqual(result.returncode, 0)
            self.assertIn(b"must be root-owned mode 0600", result.stderr)
            self.assertEqual(dest.read_bytes(), b"generated but insecure synthetic key\n")

    def test_onboard_requests_explicit_confirmation_before_environment_or_stage(self):
        with patch.object(lifecycle, "confirm_action") as confirm:
            with patch.object(
                lifecycle.shutil,
                "which",
                side_effect=lambda name: None if name == "tailscale" else "/usr/bin/fish",
            ):
                with self.assertRaises(lifecycle.LifecycleError):
                    lifecycle.run_lifecycle(
                        "onboard", "rowan", "rowan@agent-rowan"
                    )
        confirm.assert_called_once_with("ONBOARD", "rowan")

    def test_update_remote_script_rotates_idempotently_and_refuses_unexpected_key(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            dest = root / "ssh_host_ed25519_key"
            old_bytes = b"old synthetic remote key\n"
            new_bytes = b"new synthetic remote key\n"
            old_key = root / "old"
            new_key = root / "new"
            old_key.write_bytes(old_bytes)
            new_key.write_bytes(new_bytes)
            old_key.chmod(0o600)
            new_key.chmod(0o600)
            dest.write_bytes(old_bytes)
            dest.chmod(0o600)
            script = self.update_script_for(root)
            env = self.fake_remote_env(root)
            digests = (lifecycle.sha256_file(old_key), lifecycle.sha256_file(new_key))

            result = self.run_remote_script(
                script, dest, *digests, input_bytes=new_bytes, env=env
            )
            self.assertEqual(result.returncode, 0, result.stderr.decode())
            self.assertIn(b"updated", result.stdout)
            self.assertEqual(dest.read_bytes(), new_bytes)

            result = self.run_remote_script(
                script, dest, *digests, input_bytes=new_bytes, env=env
            )
            self.assertEqual(result.returncode, 0, result.stderr.decode())
            self.assertIn(b"already-updated", result.stdout)

            unexpected = b"different synthetic key\n"
            dest.write_bytes(unexpected)
            result = self.run_remote_script(
                script, dest, *digests, input_bytes=new_bytes, env=env
            )
            self.assertNotEqual(result.returncode, 0)
            self.assertIn(b"Refusing to replace an unexpected host key", result.stderr)
            self.assertEqual(dest.read_bytes(), unexpected)

    def test_update_remote_script_restores_old_key_after_failed_final_check(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            dest = root / "ssh_host_ed25519_key"
            old_bytes = b"old synthetic remote key\n"
            new_bytes = b"new synthetic remote key\n"
            old_key = root / "old"
            new_key = root / "new"
            old_key.write_bytes(old_bytes)
            new_key.write_bytes(new_bytes)
            old_key.chmod(0o600)
            new_key.chmod(0o600)
            dest.write_bytes(old_bytes)
            dest.chmod(0o600)
            result = self.run_remote_script(
                self.update_script_for(root),
                dest,
                lifecycle.sha256_file(old_key),
                lifecycle.sha256_file(new_key),
                input_bytes=new_bytes,
                env=self.fake_remote_env(root, fail_second_stat=True),
            )

            self.assertNotEqual(result.returncode, 0)
            self.assertIn(b"restored the old key", result.stderr)
            self.assertEqual(dest.read_bytes(), old_bytes)

    def test_remove_remote_script_deletes_only_matching_identity(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            dest = root / "ssh_host_ed25519_key"
            key = root / "managed"
            key.write_bytes(b"synthetic managed key\n")
            key.chmod(0o600)
            env = self.fake_remote_env(root)

            dest.write_bytes(key.read_bytes())
            dest.chmod(0o600)
            result = self.run_remote_script(
                self.remove_script_for(root),
                dest,
                lifecycle.sha256_file(key),
                env=env,
            )
            self.assertEqual(result.returncode, 0, result.stderr.decode())
            self.assertIn(b"removed", result.stdout)
            self.assertFalse(dest.exists())

            unexpected = b"another synthetic key\n"
            dest.write_bytes(unexpected)
            dest.chmod(0o600)
            result = self.run_remote_script(
                self.remove_script_for(root),
                dest,
                lifecycle.sha256_file(key),
                env=env,
            )
            self.assertNotEqual(result.returncode, 0)
            self.assertIn(b"Refusing to remove a different host key", result.stderr)
            self.assertEqual(dest.read_bytes(), unexpected)

            dest.unlink()
            result = self.run_remote_script(
                self.remove_script_for(root),
                dest,
                lifecycle.sha256_file(key),
                env=env,
            )
            self.assertEqual(result.returncode, 0)
            self.assertIn(b"already-absent", result.stdout)

    def test_update_rejects_identical_local_identities_without_remote_call(self):
        with tempfile.TemporaryDirectory() as directory:
            old_key = Path(directory) / "old"
            new_key = Path(directory) / "new"
            key_bytes = b"same synthetic key\n"
            old_key.write_bytes(key_bytes)
            new_key.write_bytes(key_bytes)
            old_key.chmod(0o600)
            new_key.chmod(0o600)

            with patch.object(lifecycle.subprocess, "run") as remote:
                with self.assertRaises(lifecycle.LifecycleError):
                    lifecycle.run_remote_update(
                        old_key,
                        new_key,
                        "rowan@agent-rowan",
                        lifecycle.destination(False),
                    )
            remote.assert_not_called()

    def test_remove_checks_remote_identity_without_sending_private_key(self):
        with tempfile.TemporaryDirectory() as directory:
            key_path = Path(directory) / "key"
            key_path.write_bytes(b"synthetic-test-key\n")
            key_path.chmod(0o600)
            calls = {}

            def fake_run(args, **kwargs):
                calls["args"] = args
                calls["kwargs"] = kwargs
                return subprocess.CompletedProcess(args, 0, b"removed\n", b"")

            with patch.object(lifecycle.subprocess, "run", side_effect=fake_run):
                result = lifecycle.run_remote_remove(
                    key_path, "rowan@agent-rowan", lifecycle.destination(False)
                )

            self.assertEqual(result, "removed")
            self.assertIs(calls["kwargs"]["stdin"], subprocess.DEVNULL)
            self.assertIn(lifecycle.sha256_file(key_path), calls["args"][3])
            self.assertIn("Refusing to remove a different host key", calls["args"][3])

    def test_decommission_removes_local_files_only_after_remote_success(self):
        with tempfile.TemporaryDirectory() as directory:
            private_root = Path(directory) / "private"
            public_root = Path(directory) / "public"
            private = private_root / "hosts/rowan/ssh_host_ed25519_key.gpg"
            public = public_root / "hosts/rowan/ssh_host_ed25519_key.pub"
            private.parent.mkdir(parents=True)
            public.parent.mkdir(parents=True)
            private.write_bytes(b"synthetic encrypted fixture")
            public.write_text("synthetic public fixture\n")
            staged_key = Path(directory) / "staged-key"
            staged_key.write_bytes(b"synthetic key\n")
            staged_key.chmod(0o600)

            with patch.object(
                lifecycle,
                "run_remote_remove",
                side_effect=lifecycle.LifecycleError("remote mismatch"),
            ):
                with self.assertRaises(lifecycle.LifecycleError):
                    lifecycle.decommission_identity(
                        "rowan",
                        "rowan@agent-rowan",
                        lifecycle.destination(False),
                        staged_key,
                        private_root,
                        public_root,
                    )
            self.assertTrue(private.exists())
            self.assertTrue(public.exists())

            with patch.object(
                lifecycle,
                "run_remote_remove",
                return_value="removed",
            ):
                lifecycle.decommission_identity(
                    "rowan",
                    "rowan@agent-rowan",
                    lifecycle.destination(False),
                    staged_key,
                    private_root,
                    public_root,
                )
            self.assertFalse(private.exists())
            self.assertFalse(public.exists())

    def test_local_retirement_uses_key_id_and_removes_only_managed_files(self):
        with tempfile.TemporaryDirectory() as directory:
            private_root = Path(directory) / "private"
            public_root = Path(directory) / "public"
            private = private_root / "hosts/old-rowan/ssh_host_ed25519_key.gpg"
            public = public_root / "hosts/old-rowan/ssh_host_ed25519_key.pub"
            private.parent.mkdir(parents=True)
            public.parent.mkdir(parents=True)
            private.write_bytes(b"synthetic encrypted fixture")
            public.write_text("synthetic public fixture\n")

            lifecycle.remove_local_identity("old-rowan", private_root, public_root)

            self.assertFalse(private.exists())
            self.assertFalse(public.exists())

    def test_local_removal_refuses_symlinked_host_directory(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            private_root = root / "private"
            public_root = root / "public"
            outside = root / "outside"
            outside.mkdir()
            private_root.mkdir()
            public_root.mkdir()
            (private_root / "hosts").mkdir()
            (private_root / "hosts/rowan").symlink_to(outside, target_is_directory=True)
            (outside / "ssh_host_ed25519_key.gpg").write_bytes(b"fixture")
            public_file = public_root / "hosts/rowan/ssh_host_ed25519_key.pub"
            public_file.parent.mkdir(parents=True)
            public_file.write_text("public fixture\n")

            with self.assertRaises(lifecycle.LifecycleError):
                lifecycle.remove_local_identity("rowan", private_root, public_root)
            self.assertTrue((outside / "ssh_host_ed25519_key.gpg").exists())
            self.assertTrue(public_file.exists())

    @unittest.skipUnless(shutil.which("fish"), "fish is not installed")
    def test_cleanup_accepts_actual_persist_staging_layout(self):
        runtime_dir = Path("/run/user") / str(os.getuid())
        if not runtime_dir.is_dir() or not os.access(runtime_dir, os.W_OK):
            self.skipTest("this environment has no writable per-user /run directory")
        stage = Path(tempfile.mkdtemp(prefix="nixos-host-identity.test-", dir=runtime_dir))
        try:
            key = stage / "persist/etc/ssh/ssh_host_ed25519_key"
            key.parent.mkdir(parents=True)
            key.write_text("synthetic fixture only\n")
            cleanup_script = SCRIPT.parent / "cleanup-host-identity.fish"
            result = subprocess.run(
                ["fish", str(cleanup_script), str(stage)],
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertFalse(stage.exists())
        finally:
            if stage.exists():
                shutil.rmtree(stage)


if __name__ == "__main__":
    unittest.main()
