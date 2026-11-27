#!/usr/bin/env fish

if test (count $argv) -ne 1
    printf 'Usage: stage-host-identity <host>\n' >&2
    exit 2
end

set -l host $argv[1]
if not string match -rq '^[a-z0-9][a-z0-9-]*$' -- $host
    printf 'Invalid host name.\n' >&2
    exit 2
end

set -l script_dir (dirname (realpath (status filename)))
set -l repo_root (realpath "$script_dir/..")
set -l public_key "$repo_root/public/hosts/$host/ssh_host_ed25519_key.pub"
if not test -f "$public_key"
    printf 'No published host public key for %s.\n' $host >&2
    exit 1
end

set -gx PASSWORD_STORE_DIR "$repo_root/private"
set -l runtime_dir "/run/user/"(id -u)
if not string match -q '/run/*' -- "$runtime_dir"; or not test -d "$runtime_dir"
    printf 'A user runtime directory under /run is required.\n' >&2
    exit 1
end

umask 077
set -l stage (mktemp -d "$runtime_dir/nixos-host-identity.XXXXXX")
if test $status -ne 0; or test -z "$stage"
    printf 'Could not create private /run staging directory.\n' >&2
    exit 1
end
chmod 0700 "$stage"
mkdir -p "$stage/persist/etc/ssh"
set -l raw "$stage/host-key.raw"
set -l private_key "$stage/persist/etc/ssh/ssh_host_ed25519_key"
set -l public_copy "$stage/persist/etc/ssh/ssh_host_ed25519_key.pub"
set -l derived_public "$stage/derived.pub"

# Keep pass output out of the terminal, command line, logs, and Nix store.
pass show "hosts/$host/ssh_host_ed25519_key" > "$raw"
if test $status -ne 0
    rm -rf -- "$stage"
    printf 'Could not unlock the pass entry; check YubiKey presence and retry.\n' >&2
    exit 1
end
chmod 0600 "$raw"

python3 "$script_dir/normalize-openssh-private-key.py" "$raw" "$private_key"
if test $status -ne 0
    rm -rf -- "$stage"
    printf 'The pass entry is not a valid OpenSSH private key.\n' >&2
    exit 1
end
chmod 0600 "$private_key"
install -m 0644 "$public_key" "$public_copy"

ssh-keygen -y -f "$private_key" > "$derived_public" 2>/dev/null
if test $status -ne 0
    rm -rf -- "$stage"
    printf 'OpenSSH rejected the staged private key.\n' >&2
    exit 1
end
python3 "$script_dir/verify-ssh-key-pair.py" "$derived_public" "$public_copy"
if test $status -ne 0
    rm -rf -- "$stage"
    printf 'Staged private key does not match the published public key.\n' >&2
    exit 1
end

rm -f -- "$raw" "$derived_public"
chmod 0700 "$stage" "$stage/persist" "$stage/persist/etc" "$stage/persist/etc/ssh"
printf '%s\n' "$stage"
