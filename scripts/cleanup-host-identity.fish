#!/usr/bin/env fish

if test (count $argv) -ne 1
    printf 'Usage: cleanup-host-identity <stage-dir>\n' >&2
    exit 2
end

set -l stage (realpath -m -- "$argv[1]")
set -l runtime_prefix "/run/user/"(id -u)"/nixos-host-identity."
if not string match -q "$runtime_prefix*" -- "$stage"
    printf 'Refusing to remove a path outside this user\'s identity staging area.\n' >&2
    exit 1
end
if not test -d "$stage"; or not test -f "$stage/persist/etc/ssh/ssh_host_ed25519_key"
    printf 'The requested identity staging directory is not valid.\n' >&2
    exit 1
end
rm -rf -- "$stage"
