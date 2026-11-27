# nix-keys

SSH key management with pass + Yubikey GPG encryption for NixOS ISO deployments.

Use this repository's direnv + Devenv environment for normal key management. Run `direnv allow` once from the repository root. The flake exposes lightweight command apps and a small `nix develop` fallback.

## Overview

Private keys are GPG-encrypted via `pass` (password-store). Decryption requires Yubikey physical presence. This allows the repo to be safely hosted publicly because all sensitive data stays encrypted.

```
nix-keys/
├── private/           # GPG-encrypted pass store
│   ├── hosts/         # Host keys (encrypted)
│   └── users/         # User keys (encrypted)
└── public/            # Public keys (plaintext)
    ├── hosts/
    └── users/
```

## Quick Start

This repository uses direnv + Devenv for its normal environment. From the repository root, allow the environment once:

```bash
direnv allow
```

Then generate host keys (each private key is stored in the YubiKey-protected `pass` store):

```bash
genkey host miniserver-01
genkey host miniserver-02
genkey host miniserver-03
```

The flake also exposes the command apps directly, for example:

```bash
nix run .#genkey -- host miniserver-01
```

`nix develop` remains available as a lightweight fallback.

## Commands

### Generate Keys (requires Yubikey)

| Command | Usage | Description |
|---------|-------|-------------|
| `genkey` | `genkey host <hostname>` | Generate SSH host key (ed25519) |
| `genkey` | `genkey deploy <hostname>` | Generate deploy key (ed25519) |
| `genkey` | `genkey user <username>` | Generate user SSH key (ed25519) |

**Examples:**
```bash
# Generate SSH host keys for 'iso' host
genkey host iso

# Generate deploy key for pulling private repos
genkey deploy iso

# Generate SSH key for user 'rona'
genkey user rona
```

### GitHub Integration

| Command | Usage | Description |
|---------|-------|-------------|
| `deploy` | `deploy add <hostname> <owner/repo>` | Upload deploy key to GitHub |
| `deploy` | `deploy remove <owner/repo> <key-id>` | Remove deploy key |
| `deploy` | `deploy list <owner/repo>` | List deploy keys |

**Example:**
```bash
# Upload deploy key to GitHub repo
genkey deploy iso
deploy add iso hellst0rm/nix-secrets
```

### Create Archives

| Command | Usage | Description |
|---------|-------|-------------|
| `create` | `create -H <hostname> [-u users] [-o file] archive` | Create a plaintext tar.gz of decrypted keys; handle as secret material. |
| `create` | `create -H <hostname> [-u users] [-o file] injection` | Create a Ventoy archive containing the GPG-encrypted pass store. |
| `create` | `create info` | List host/user names without printing key contents. |

**Examples:**
```bash
# Plaintext archive: YubiKey required; keep out of the Nix store and delete after use.
create -H iso -u rona -o /run/user/$UID/iso-keys.tar.gz archive

# Encrypted Ventoy injection archive; the rescue ISO prompts for YubiKey unlock.
create -H iso -u rona -o /path/to/Ventoy/iso-keys.tar.gz injection
```

The current CLI does not have a `create disk` action; use the encrypted `injection` action for the Ventoy rescue workflow.

### Info Commands

| Command | Usage | Description |
|---------|-------|-------------|
| `list` | `list` | List all generated keys (public) |
| `show` | `show host <hostname>` | Show keys for host |
| `show` | `show user <username>` | Show keys for user |

## Workflows

### Rescue ISO / Ventoy Workflow

The rescue ISO expects an encrypted pass-store injection for the `iso` identity. The separate Ventoy drive is installer/recovery media, never a Disko target.

```bash
# From nix-keys; YubiKey is required when the ISO decrypts the archive at boot.
create -H iso -u rona -o /path/to/Ventoy/iso-keys.tar.gz injection

# Build and configure the ISO from nix-config, following docs/ISO.md.
```

`create archive` is a different mode: it decrypts private keys into a plaintext tarball. Do not put that output in Git, the Nix store, a UKI, or an appliance update bundle.

## Directory Structure

### Private (GPG-encrypted)

```
private/
├── .gpg-id                          # GPG key ID
├── hosts/<hostname>/
│   ├── ssh_host_ed25519_key.gpg     # Encrypted host key
│   └── deploy_key_ed25519.gpg       # Encrypted deploy key
└── users/<username>/
    └── id_ed25519.gpg               # Encrypted user key
```

### Public (plaintext)

```
public/
├── hosts/<hostname>/
│   ├── ssh_host_ed25519_key.pub     # Public host key
│   └── deploy_key_ed25519.pub       # Public deploy key
└── users/<username>/
    └── id_ed25519.pub               # Public user key
```

## Accessing Private Keys

Private keys require Yubikey for decryption:

```bash
# In the nix-keys directory
PASSWORD_STORE_DIR=./private pass show hosts/iso/ssh_host_ed25519_key
PASSWORD_STORE_DIR=./private pass show hosts/iso/deploy_key_ed25519
PASSWORD_STORE_DIR=./private pass show users/rona/id_ed25519
```

Or inside the Devenv shell (PASSWORD_STORE_DIR is set automatically):

```bash
devenv shell -- pass show hosts/iso/ssh_host_ed25519_key >/dev/null
```

The direnv/Devenv shell sets `PASSWORD_STORE_DIR` to `./private`; outside it, prefix `pass` commands with `PASSWORD_STORE_DIR=./private`. Suppress command output when checking private entries.

## NixOS Anywhere Host-Key Staging

Use the Devenv command to place a host identity into a mode-0600 `/run` extra-files tree. For appliance hosts, it stages the files under `persist/etc/ssh/` so impermanence can link them into `/etc/ssh` during activation. The key is read from `pass`, normalized, and checked against the published public key without printing key material:

```fish
set stage (stage-host-identity nanoserver-01)
# Pass only the staging directory to nixos-anywhere --extra-files.
# After the install attempt, remove the private staging tree:
cleanup-host-identity "$stage"
```

Use this instead of `pass show` for installation. The YubiKey prompt remains user-controlled; never redirect private output to the terminal, logs, repository, or Nix store. `cleanup-host-identity` accepts only this user's `/run/user/.../nixos-host-identity.*` staging paths.

## Running Host-Key Lifecycle over Tailscale SSH

For a running host, use the nix-keys lifecycle commands over Tailscale SSH. The destination account must have noninteractive sudo -n access. Private bytes travel only through SSH stdin; locally they are staged under /run and cleaned up. install is for an empty destination and refuses a different existing key. A new host commonly has an OpenSSH-generated key already, so use the explicit onboard command to replace it.

```fish
# Choose one: empty destination
install-host-identity rowan rowan@agent-rowan

# Or, if OpenSSH already generated a key
onboard-host-identity rowan rowan@agent-rowan

verify-host-identity rowan rowan@agent-rowan

# Persistent appliance path, if the host configuration expects it
install-host-identity nanoserver-01 rona@nanoserver-01 --persistent
verify-host-identity nanoserver-01 rona@nanoserver-01 --persistent
```

Lifecycle commands require an interactive terminal. Install, onboard, update, verify, and decommission stage through YubiKey/GPG under /run and clean up afterward. Private bytes travel only over SSH stdin; remote operations require noninteractive sudo -n. The default path is /etc/ssh/ssh_host_ed25519_key; --persistent selects /persist/etc/ssh/ssh_host_ed25519_key.

Onboarding requires typing ONBOARD <host-id>. It replaces only an existing regular root-owned mode-0600 key, keeps a temporary rollback copy under /run, atomically installs and verifies the managed key, and restores the old key if verification fails. It does not restart OpenSSH; the running daemon may continue using its in-memory key until a normal restart, and clients may then warn because the fingerprint changes. Restart only when separately authorized. If the destination is empty, use install instead.

### Rotate a Host Identity

Always generate a distinct key id; genkey host refuses to overwrite an existing host identity. Keep both managed identities until the SOPS cutover is complete:

1. Generate a new identity with nix-ops host-key-generate <new-key-id> (or genkey host <new-key-id> in nix-keys).
2. Add its public-key-derived age recipient in nix-secrets and re-encrypt the affected files using the existing SOPS workflow. Do this before replacing the target key.
3. Run nix-ops host-key-update <old-key-id> <new-key-id> <user@tailscale-host>. The command requires typed confirmation, verifies that the remote file matches the old key, atomically replaces it, and checks the new digest. If final verification fails, it attempts to restore the old key.
4. Verify with nix-ops host-key-verify <new-key-id> <user@tailscale-host>.
5. Remove the old age recipient and re-encrypt the affected files. Only then run nix-ops host-key-retire <old-key-id> to delete the old encrypted private file and public file from nix-keys. This last command is local-only and requires typed confirmation.

### Decommission a Host Identity

After removing the recipient from any active SOPS files and re-encrypting them, run nix-ops host-key-remove <key-id> <user@tailscale-host>. It requires typed confirmation, removes the remote file only when its digest and permissions match the selected managed identity, and then deletes that identity's encrypted private and public files from nix-keys. If the remote file is already absent, local cleanup can still complete; if it contains a different key, removal stops and preserves the local files.

Decommission does not restart services or run ssh-keygen. Normal NixOS/OpenSSH startup may regenerate a host key later if configured to do so; hosts without that lifecycle support need separate host configuration. No target was contacted by adding these commands.

This lifecycle is separate from deploy: deploy keys authenticate Git operations against private GitHub repositories. Host public keys may be SOPS age recipients; coordinate recipient removal and re-encryption before retiring or decommissioning their managed private keys.

## Key Types

**SSH Host Keys** (`hosts/<hostname>/ssh_host_ed25519_key`)
- Identify the server to clients
- Prevent MITM warnings on reconnect
- Generated with `genkey host`

**Deploy Keys** (`hosts/<hostname>/deploy_key_ed25519`)
- Read-only access to private git repos
- Used for cloning during installation
- Generated with `genkey deploy`
- Upload to GitHub with `deploy add`

**User Keys** (`users/<username>/id_ed25519`)
- Personal SSH authentication
- Generated with `genkey user`

## GPG Troubleshooting

If `pass insert` reports that GPG has “no assurance” a recipient key belongs to the named user, verify the full fingerprint against your own YubiKey-backed key. If it matches, set local ownertrust with `gpg --edit-key <verified-full-fingerprint>`, then choose `trust`, level `5` (ultimate), and `quit`. Do not use `trust-model always` as a global workaround.

If key generation fails while storing the private key, do not use the corresponding `.pub` as a SOPS recipient. Rerun key generation only after pass encryption succeeds, then verify the encrypted pass entry exists without printing its contents.

## GPG Key Info

GPG Key ID: `82D7B6F3AF8297688F10508CB692AA74EC31CD0B`

The private GPG key resides on Yubikey. Physical touch is required for all decryption operations (key generation, disk/archive creation).

## Integration with nix-config

The ISO configuration automatically detects and loads keys:
- Mounts disk labeled `nixos-keys`
- Copies keys to correct locations
- Sets proper permissions
- No manual intervention needed

See: `../nix-config/hosts/iso/README.md` for ISO configuration details.

## Repository Visibility

This repository is intended to be public. Private key material remains encrypted in `pass` and protected by Yubikey-backed GPG operations.
