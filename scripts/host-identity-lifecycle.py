#!/usr/bin/env python3
"""Manage pass-backed SSH host identities over Tailscale SSH."""

from __future__ import annotations

import argparse
import hashlib
import os
from pathlib import Path
import re
import shlex
import shutil
import subprocess
import sys

HOST_PATTERN = re.compile(r"^[a-z0-9][a-z0-9-]*$")
TARGET_PATTERN = re.compile(r"^[A-Za-z0-9_.-]+@[A-Za-z0-9][A-Za-z0-9.-]*$")
DESTINATIONS = {
    "default": "/etc/ssh/ssh_host_ed25519_key",
    "persistent": "/persist/etc/ssh/ssh_host_ed25519_key",
}
STAGE_PREFIX = "nixos-host-identity."


class LifecycleError(Exception):
    """A safe, user-facing lifecycle failure."""


INSTALL_SCRIPT = r"""set -eu
dest=$1
expected=$2
dir=$(dirname "$dest")
test -d "$dir" || { printf 'Host key directory is missing.\n' >&2; exit 1; }
umask 077
lock=/run/nixos-host-key-lifecycle.lock
mkdir "$lock" || {
  printf 'Another host-key lifecycle operation is running or left a stale lock.\n' >&2
  exit 1
}
tmp=""
cleanup() {
  if [ -n "$tmp" ]; then rm -f -- "$tmp"; fi
  rmdir "$lock" 2>/dev/null || true
}
trap cleanup EXIT
trap 'exit 1' HUP INT TERM
tmp=$(mktemp "$dir/.nixos-host-key.XXXXXX")
cat > "$tmp"
chmod 0600 "$tmp"
actual=$(sha256sum "$tmp" | cut -d ' ' -f 1)
[ "$actual" = "$expected" ] || {
  printf 'Transferred key integrity check failed.\n' >&2
  exit 1
}
if [ -e "$dest" ] || [ -L "$dest" ]; then
  if [ -f "$dest" ] && [ ! -L "$dest" ]; then
    existing=$(sha256sum "$dest" | cut -d ' ' -f 1)
    mode=$(stat -c '%u:%g:%a' "$dest")
    if [ "$existing" = "$expected" ] && [ "$mode" = '0:0:600' ]; then
      printf 'already-installed\n'
      exit 0
    fi
  fi
  printf 'Refusing to replace a different existing host key.\n' >&2
  exit 1
fi
ln -- "$tmp" "$dest" || {
  printf 'Host key appeared during install; refusing to overwrite.\n' >&2
  exit 1
}
mode=$(stat -c '%u:%g:%a' "$dest")
if [ "$mode" != '0:0:600' ]; then
  if [ -f "$dest" ] && [ ! -L "$dest" ]; then
    installed=$(sha256sum "$dest" | cut -d ' ' -f 1)
    if [ "$installed" = "$expected" ]; then rm -f -- "$dest"; fi
  fi
  printf 'Installed host key has unexpected ownership or mode.\n' >&2
  exit 1
fi
printf 'installed\n'
"""

ONBOARD_SCRIPT = r"""set -eu
dest=$1
expected=$2
dir=$(dirname "$dest")
test -d "$dir" || { printf 'Host key directory is missing.\n' >&2; exit 1; }
umask 077
lock=/run/nixos-host-key-lifecycle.lock
mkdir "$lock" || {
  printf 'Another host-key lifecycle operation is running or left a stale lock.\n' >&2
  exit 1
}
tmpdir=""
tmp_dest=""
updated=0
committed=0
preserve_backup=0
rollback_old() {
  rollback=$(mktemp "$dir/.nixos-host-key-rollback.XXXXXX") || return 1
  install -m 0600 "$tmpdir/old" "$rollback" || {
    rm -f -- "$rollback"
    return 1
  }
  mv -f -- "$rollback" "$dest" || {
    rm -f -- "$rollback"
    return 1
  }
  updated=0
}
cleanup() {
  result=$?
  trap - EXIT
  if [ "$updated" -eq 1 ] && [ "$committed" -eq 0 ]; then
    if rollback_old; then
      preserve_backup=0
      printf 'Onboarding was interrupted; restored the original key.\n' >&2
    else
      preserve_backup=1
      printf 'Onboarding rollback failed; original key backup remains at %s.\n' "$tmpdir" >&2
    fi
  fi
  if [ -n "$tmp_dest" ]; then rm -f -- "$tmp_dest"; fi
  if [ "$preserve_backup" -eq 0 ] && [ -n "$tmpdir" ]; then rm -rf -- "$tmpdir"; fi
  rmdir "$lock" 2>/dev/null || true
  return "$result"
}
trap cleanup EXIT
trap 'exit 1' HUP INT TERM
tmpdir=$(mktemp -d /run/nixos-host-onboard.XXXXXX)
cat > "$tmpdir/new"
chmod 0600 "$tmpdir/new"
new_actual=$(sha256sum "$tmpdir/new" | cut -d ' ' -f 1)
[ "$new_actual" = "$expected" ] || {
  printf 'Transferred host key integrity check failed.\n' >&2
  exit 1
}
if [ -f "$dest" ] && [ ! -L "$dest" ]; then
  mode=$(stat -c '%u:%g:%a' "$dest")
  [ "$mode" = '0:0:600' ] || {
    printf 'Existing host key must be root-owned mode 0600.\n' >&2
    exit 1
  }
  current=$(sha256sum "$dest" | cut -d ' ' -f 1)
  if [ "$current" = "$expected" ]; then
    printf 'already-onboarded\n'
    exit 0
  fi
else
  printf 'No existing regular host key to onboard; use install for an empty destination.\n' >&2
  exit 1
fi
cat "$dest" > "$tmpdir/old"
chmod 0600 "$tmpdir/old"
tmp_dest=$(mktemp "$dir/.nixos-host-key.XXXXXX")
install -m 0600 "$tmpdir/new" "$tmp_dest"
updated=1
mv -f -- "$tmp_dest" "$dest"
tmp_dest=""
current=$(sha256sum "$dest" | cut -d ' ' -f 1)
mode=$(stat -c '%u:%g:%a' "$dest")
if [ "$current" != "$expected" ] || [ "$mode" != '0:0:600' ]; then
  if rollback_old; then
    printf 'Onboarding verification failed; restored the original key.\n' >&2
  else
    preserve_backup=1
    printf 'Onboarding verification and rollback failed; original key backup remains at %s.\n' "$tmpdir" >&2
  fi
  exit 1
fi
committed=1
printf 'onboarded\n'
"""

UPDATE_SCRIPT = r"""set -eu
dest=$1
old_expected=$2
new_expected=$3
dir=$(dirname "$dest")
test -d "$dir" || { printf 'Host key directory is missing.\n' >&2; exit 1; }
umask 077
lock=/run/nixos-host-key-lifecycle.lock
mkdir "$lock" || {
  printf 'Another host-key lifecycle operation is running or left a stale lock.\n' >&2
  exit 1
}
tmpdir=""
tmp_dest=""
cleanup() {
  if [ -n "$tmpdir" ]; then rm -rf -- "$tmpdir"; fi
  if [ -n "$tmp_dest" ]; then rm -f -- "$tmp_dest"; fi
  rmdir "$lock" 2>/dev/null || true
}
trap cleanup EXIT
trap 'exit 1' HUP INT TERM
tmpdir=$(mktemp -d /run/nixos-host-key-update.XXXXXX)
cat > "$tmpdir/new"
chmod 0600 "$tmpdir/new"
new_actual=$(sha256sum "$tmpdir/new" | cut -d ' ' -f 1)
[ "$new_actual" = "$new_expected" ] || {
  printf 'Transferred replacement key integrity check failed.\n' >&2
  exit 1
}
if [ -f "$dest" ] && [ ! -L "$dest" ]; then
  current=$(sha256sum "$dest" | cut -d ' ' -f 1)
  mode=$(stat -c '%u:%g:%a' "$dest")
  if [ "$current" = "$new_expected" ] && [ "$mode" = '0:0:600' ]; then
    printf 'already-updated\n'
    exit 0
  fi
  if [ "$current" != "$old_expected" ] || [ "$mode" != '0:0:600' ]; then
    printf 'Refusing to replace an unexpected host key.\n' >&2
    exit 1
  fi
else
  printf 'Expected old host key is missing or not a regular file.\n' >&2
  exit 1
fi
cat "$dest" > "$tmpdir/old"
chmod 0600 "$tmpdir/old"
tmp_dest=$(mktemp "$dir/.nixos-host-key.XXXXXX")
install -m 0600 "$tmpdir/new" "$tmp_dest"
mv -f -- "$tmp_dest" "$dest"
tmp_dest=""
current=$(sha256sum "$dest" | cut -d ' ' -f 1)
mode=$(stat -c '%u:%g:%a' "$dest")
if [ "$current" != "$new_expected" ] || [ "$mode" != '0:0:600' ]; then
  rollback=$(mktemp "$dir/.nixos-host-key-rollback.XXXXXX")
  install -m 0600 "$tmpdir/old" "$rollback"
  mv -f -- "$rollback" "$dest"
  printf 'Update verification failed; restored the old key.\n' >&2
  exit 1
fi
printf 'updated\n'
"""

VERIFY_SCRIPT = r"""set -eu
dest=$1
expected=$2
test -f "$dest" && test ! -L "$dest" || {
  printf 'Host key is missing or is not a regular file.\n' >&2
  exit 1
}
mode=$(stat -c '%u:%g:%a' "$dest")
[ "$mode" = '0:0:600' ] || {
  printf 'Host key ownership or mode is incorrect.\n' >&2
  exit 1
}
actual=$(sha256sum "$dest" | cut -d ' ' -f 1)
[ "$actual" = "$expected" ] || {
  printf 'Installed host key does not match the managed identity.\n' >&2
  exit 1
}
printf 'verified\n'
"""

REMOVE_SCRIPT = r"""set -eu
dest=$1
expected=$2
umask 077
lock=/run/nixos-host-key-lifecycle.lock
mkdir "$lock" || {
  printf 'Another host-key lifecycle operation is running or left a stale lock.\n' >&2
  exit 1
}
cleanup() { rmdir "$lock" 2>/dev/null || true; }
trap cleanup EXIT
trap 'exit 1' HUP INT TERM
if [ ! -e "$dest" ] && [ ! -L "$dest" ]; then
  printf 'already-absent\n'
  exit 0
fi
test -f "$dest" && test ! -L "$dest" || {
  printf 'Refusing to remove a non-regular host key.\n' >&2
  exit 1
}
mode=$(stat -c '%u:%g:%a' "$dest")
actual=$(sha256sum "$dest" | cut -d ' ' -f 1)
[ "$mode" = '0:0:600' ] && [ "$actual" = "$expected" ] || {
  printf 'Refusing to remove a different host key.\n' >&2
  exit 1
}
rm -f -- "$dest"
test ! -e "$dest" || {
  printf 'Host key removal failed.\n' >&2
  exit 1
}
printf 'removed\n'
"""


def validate_host(host: str) -> str:
    if not HOST_PATTERN.fullmatch(host):
        raise LifecycleError("Invalid host key name.")
    return host


def validate_target(target: str) -> str:
    if not TARGET_PATTERN.fullmatch(target):
        raise LifecycleError(
            "Target must be user@Tailscale-host, using only letters, digits, dots, underscores, and hyphens."
        )
    return target


def destination(persistent: bool) -> str:
    return DESTINATIONS["persistent" if persistent else "default"]


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(64 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def remote_command(script: str, dest: str, *digests: str) -> str:
    if dest not in DESTINATIONS.values():
        raise LifecycleError("Unsupported host key destination.")
    if not digests or any(not re.fullmatch(r"[0-9a-f]{64}", item) for item in digests):
        raise LifecycleError("Invalid local key digest.")
    return (
        "sudo -n sh -c "
        + shlex.quote(script)
        + " sh "
        + shlex.quote(dest)
        + " "
        + " ".join(shlex.quote(item) for item in digests)
    )


def validate_staged_key(key_path: Path) -> None:
    if key_path.is_symlink() or not key_path.is_file():
        raise LifecycleError("Staged private key is missing or invalid.")
    metadata = key_path.stat()
    if metadata.st_uid != os.getuid() or metadata.st_mode & 0o777 != 0o600:
        raise LifecycleError("Staged private key must be owned by this user with mode 0600.")


def remote_result(result: subprocess.CompletedProcess, expected: set[str], action: str) -> str:
    if result.returncode:
        raise LifecycleError(
            f"Tailscale SSH {action} failed (exit {result.returncode}); "
            "check connectivity, target permissions, and passwordless sudo."
        )
    lines = result.stdout.decode("utf-8", errors="replace").splitlines()
    status = next((line.strip() for line in reversed(lines) if line.strip() in expected), None)
    if status is None:
        raise LifecycleError(f"Remote {action} returned an unexpected result.")
    return status


def run_remote_install(key_path: Path, target: str, dest: str) -> str:
    target = validate_target(target)
    validate_staged_key(key_path)
    command = remote_command(INSTALL_SCRIPT, dest, sha256_file(key_path))
    with key_path.open("rb") as private_key:
        result = subprocess.run(
            ["tailscale", "ssh", target, command],
            stdin=private_key,
            capture_output=True,
            check=False,
        )
    return remote_result(result, {"installed", "already-installed"}, "install")


def run_remote_update(
    old_key_path: Path, new_key_path: Path, target: str, dest: str
) -> str:
    target = validate_target(target)
    validate_staged_key(old_key_path)
    validate_staged_key(new_key_path)
    old_digest = sha256_file(old_key_path)
    new_digest = sha256_file(new_key_path)
    if old_digest == new_digest:
        raise LifecycleError("Old and new host identities are identical.")
    command = remote_command(UPDATE_SCRIPT, dest, old_digest, new_digest)
    with new_key_path.open("rb") as private_key:
        result = subprocess.run(
            ["tailscale", "ssh", target, command],
            stdin=private_key,
            capture_output=True,
            check=False,
        )
    return remote_result(result, {"updated", "already-updated"}, "update")


def run_remote_onboard(key_path: Path, target: str, dest: str) -> str:
    target = validate_target(target)
    validate_staged_key(key_path)
    command = remote_command(ONBOARD_SCRIPT, dest, sha256_file(key_path))
    with key_path.open("rb") as private_key:
        result = subprocess.run(
            ["tailscale", "ssh", target, command],
            stdin=private_key,
            capture_output=True,
            check=False,
        )
    return remote_result(result, {"onboarded", "already-onboarded"}, "onboarding")


def run_remote_verify(key_path: Path, target: str, dest: str) -> None:
    target = validate_target(target)
    validate_staged_key(key_path)
    command = remote_command(VERIFY_SCRIPT, dest, sha256_file(key_path))
    result = subprocess.run(
        ["tailscale", "ssh", target, command],
        stdin=subprocess.DEVNULL,
        capture_output=True,
        check=False,
    )
    remote_result(result, {"verified"}, "verification")


def run_remote_remove(key_path: Path, target: str, dest: str) -> str:
    target = validate_target(target)
    validate_staged_key(key_path)
    command = remote_command(REMOVE_SCRIPT, dest, sha256_file(key_path))
    result = subprocess.run(
        ["tailscale", "ssh", target, command],
        stdin=subprocess.DEVNULL,
        capture_output=True,
        check=False,
    )
    return remote_result(result, {"removed", "already-absent"}, "removal")


def local_identity_paths(
    host: str, private_root: Path | None = None, public_root: Path | None = None
) -> tuple[Path, Path]:
    validate_host(host)
    script_dir = Path(__file__).resolve().parent
    private_root = private_root or script_dir.parent / "private"
    public_root = public_root or script_dir.parent / "public"
    private_file = private_root / "hosts" / host / "ssh_host_ed25519_key.gpg"
    public_file = public_root / "hosts" / host / "ssh_host_ed25519_key.pub"
    for root, path in ((private_root, private_file), (public_root, public_file)):
        if root.is_symlink():
            raise LifecycleError("Refusing to remove an unexpected local key path.")
        current = root
        for component in path.relative_to(root).parts[:-1]:
            current = current / component
            if current.is_symlink():
                raise LifecycleError("Refusing to remove an unexpected local key path.")
        if path.is_symlink() or (path.exists() and not path.is_file()):
            raise LifecycleError("Refusing to remove an unexpected local key path.")
    return private_file, public_file


def remove_local_identity(
    host: str, private_root: Path | None = None, public_root: Path | None = None
) -> str:
    files = local_identity_paths(host, private_root, public_root)
    existing = [path for path in files if path.exists()]
    for path in existing:
        try:
            path.unlink()
        except OSError as error:
            raise LifecycleError(
                f"Could not remove local managed key file {path}; fix permissions and rerun cleanup."
            ) from error
    return "removed" if existing else "already-absent"


def decommission_identity(
    host: str,
    target: str,
    dest: str,
    key_path: Path,
    private_root: Path | None = None,
    public_root: Path | None = None,
) -> str:
    local_identity_paths(host, private_root, public_root)
    result = run_remote_remove(key_path, target, dest)
    remove_local_identity(host, private_root, public_root)
    return result


def runtime_stage(stage_text: str) -> Path:
    lines = stage_text.splitlines()
    if len(lines) != 1:
        raise LifecycleError("Staging returned an invalid path.")
    stage = Path(lines[0]).resolve(strict=True)
    expected_parent = Path("/run/user") / str(os.getuid())
    if (
        stage.parent != expected_parent
        or not stage.name.startswith(STAGE_PREFIX)
        or not stage.is_dir()
    ):
        raise LifecycleError("Staging path is outside this user's guarded /run area.")
    return stage


def configure_gpg_tty(env: dict[str, str]) -> None:
    if not sys.stdin.isatty():
        raise LifecycleError("Run this command from an interactive terminal for the YubiKey/GPG prompt.")
    try:
        env["GPG_TTY"] = os.ttyname(sys.stdin.fileno())
    except OSError as error:
        raise LifecycleError("Could not identify the interactive GPG terminal.") from error
    agent = shutil.which("gpg-connect-agent")
    if agent:
        subprocess.run(
            [agent, "updatestartuptty", "/bye"],
            env=env,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            check=False,
        )


def confirm_action(action: str, host: str) -> None:
    if not sys.stdin.isatty():
        raise LifecycleError(f"Run this command interactively and confirm {action} {host}.")
    expected = f"{action} {host}"
    if input(f"Type '{expected}' to continue: ") != expected:
        raise LifecycleError("Confirmation did not match; no operation performed.")


def stage_identity(host: str, fish: str, script_dir: Path, env: dict[str, str]) -> tuple[Path, Path]:
    staged = subprocess.run(
        [fish, str(script_dir / "stage-host-identity.fish"), host],
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    if staged.returncode:
        if staged.stderr:
            sys.stderr.write(staged.stderr)
        raise LifecycleError(f"Host identity staging failed for {host}.")
    stage = runtime_stage(staged.stdout)
    return stage, stage / "persist/etc/ssh/ssh_host_ed25519_key"


def cleanup_stages(stages: list[Path], fish: str, script_dir: Path, env: dict[str, str]) -> None:
    for stage in reversed(stages):
        cleanup = subprocess.run(
            [fish, str(script_dir / "cleanup-host-identity.fish"), str(stage)],
            env=env,
            capture_output=True,
            text=True,
            check=False,
        )
        if cleanup.returncode:
            print(
                f"Temporary key cleanup failed; run cleanup-host-identity {stage}",
                file=sys.stderr,
            )


def run_lifecycle(
    action: str,
    host: str,
    target: str | None = None,
    persistent: bool = False,
    new_host: str | None = None,
) -> str:
    validate_host(host)
    if action != "retire":
        if target is None:
            raise LifecycleError("A Tailscale SSH target is required.")
        validate_target(target)
    if action == "update":
        if not new_host:
            raise LifecycleError("A distinct new host key id is required for update.")
        validate_host(new_host)
        if host == new_host:
            raise LifecycleError("Use a distinct new key id for rotation.")
        confirm_action("UPDATE", f"{host} {new_host}")
    elif action == "onboard":
        confirm_action("ONBOARD", host)
    elif action == "remove":
        confirm_action("REMOVE", host)
    elif action == "retire":
        confirm_action("RETIRE", host)
        return remove_local_identity(host)

    if not shutil.which("tailscale"):
        raise LifecycleError("tailscale is not available in this Devenv.")
    fish = shutil.which("fish")
    if not fish:
        raise LifecycleError("fish is required to stage and clean up the managed key.")

    script_dir = Path(__file__).resolve().parent
    env = os.environ.copy()
    env["PASSWORD_STORE_DIR"] = str(script_dir.parent / "private")
    configure_gpg_tty(env)

    stages: list[Path] = []
    try:
        old_stage, old_key = stage_identity(host, fish, script_dir, env)
        stages.append(old_stage)
        dest = destination(persistent)
        if action == "install":
            return run_remote_install(old_key, target, dest)
        if action == "onboard":
            return run_remote_onboard(old_key, target, dest)
        if action == "verify":
            run_remote_verify(old_key, target, dest)
            return "verified"
        if action == "remove":
            return decommission_identity(host, target, dest, old_key)
        if action == "update":
            new_stage, new_key = stage_identity(new_host, fish, script_dir, env)
            stages.append(new_stage)
            return run_remote_update(old_key, new_key, target, dest)
        raise LifecycleError("Unsupported host-key lifecycle operation.")
    finally:
        cleanup_stages(stages, fish, script_dir, env)


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Manage pass-backed host SSH identities over Tailscale SSH."
    )
    subparsers = parser.add_subparsers(dest="action", required=True)
    for action in ("install", "onboard", "verify", "remove"):
        command = subparsers.add_parser(action)
        command.add_argument("host", help="nix-keys host identity name")
        command.add_argument("target", help="Tailscale SSH target in user@host form")
        command.add_argument(
            "--persistent",
            action="store_true",
            help="use /persist/etc/ssh/ssh_host_ed25519_key instead of /etc/ssh/...",
        )
    update = subparsers.add_parser("update")
    update.add_argument("host", help="current nix-keys host identity name")
    update.add_argument("new_host", help="distinct new nix-keys host identity name")
    update.add_argument("target", help="Tailscale SSH target in user@host form")
    update.add_argument("--persistent", action="store_true", help="use the /persist SSH identity path")

    retire = subparsers.add_parser("retire")
    retire.add_argument("host", help="old nix-keys host identity name; local-only removal")

    args = parser.parse_args()
    try:
        if args.action == "update":
            result = run_lifecycle("update", args.host, args.target, args.persistent, args.new_host)
        elif args.action == "retire":
            result = run_lifecycle("retire", args.host)
        else:
            result = run_lifecycle(args.action, args.host, args.target, args.persistent)
    except LifecycleError as error:
        print(str(error), file=sys.stderr)
        return 1
    if args.action == "verify":
        print(f"Host key verified for {args.host} on {args.target}.")
    elif args.action == "onboard":
        print(f"Host key {result} for {args.host} on {args.target}.")
    elif args.action == "retire":
        print(f"Local host key {result} for {args.host}.")
    else:
        print(f"Host key {result} for {args.host} on {args.target}.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
