# Rescue key material contract

Status: on 2026-10-05, the operator confirmed key/secret encryption, decryption, and injection were successfully tested and deployed with the rescue ISO. The local packet-only archive check remains partial on one metadata member; it does not contradict the deployed result. Explicit `/run` cleanup evidence and final host-key transfer to installed systems remain separate gates. Never put private-key contents, PINs, tokens, or secret values in this document.

## Distinct SSH identities

The rescue ISO's SOPS age-decryption identity is distinct from every installed host's stable SSH identity:

- **Rescue ISO SOPS identity:** encrypted pass-store entry `private/hosts/iso/ssh_host_ed25519_key.gpg`, with public counterpart `public/hosts/iso/ssh_host_ed25519_key.pub`. `nix-config` uses the private identity at `/run/rescue/ssh_host_ed25519_key` to decrypt ISO SOPS data after explicit user-controlled YubiKey/GPG unlock. It is not the installed host identity.
- **Installed host identity:** for each target `<hostname>`, encrypted entry `private/hosts/<hostname>/ssh_host_ed25519_key.gpg`, with public counterpart `public/hosts/<hostname>/ssh_host_ed25519_key.pub`. Inject only the intended target host's key via `nixos-anywhere --extra-files`. For appliance hosts that persist `/etc/ssh/ssh_host_ed25519_key` under `/persist`, place the staged files at `/persist/etc/ssh/` so impermanence can create the `/etc/ssh` links during activation. Never substitute the ISO key or use `--copy-host-keys`: that option copies the rescue ISO's SSH host key/SOPS age-decryption identity into the new host, undermining the per-host identity contract required by `sops-nix`.

These paths describe repository structure only. Matching names do not prove cryptographic correspondence; do not decrypt private material or claim correspondence without an explicitly approved verification method.

## Unlock and archive handling

- Keep YubiKey PIN entry and physical presence under direct user control. Do not automate PIN entry or bypass the user-present unlock.
- Use the encrypted `create injection` output for reusable rescue media. `create archive` is a distinct plaintext-key export and must be handled only as secret material; never place it in Git, the Nix store, the ISO, persistent storage, or logs.
- During archive extraction, materialize only the ISO SOPS age-decryption identity from the encrypted pass store, under `/run/rescue`. Other runtime secrets are separately SOPS-managed and must also remain ephemeral under `/run`. Remove the age identity when no longer needed; test extraction and cleanup on a disposable ISO before treating them as verified.

## Verification boundary

A names-only audit found public `.pub` file paths for all ten encrypted host/deploy key paths. This verifies path presence only, not key-pair correspondence. A disposable `create injection` invocation wrote under a mode-0700 directory on `/run/user` with an isolated empty GPG home; the archive was set to mode 0600 before inspection, then removed. No YubiKey interaction or decryption occurred. Its three `.gpg` entries showed OpenPGP public-key-encryption and encrypted-data packet markers; it also contained one nonempty `.gpg-id` metadata entry and three `.pub` entries. The operator-confirmed end-to-end test is the operational pass. The `.gpg-pubkey.asc` member was not classified by this local packet-only check; this is an incomplete static check, not evidence of runtime failure. Do not decrypt private entries to complete public/private correspondence without explicit approval. Explicit `/run` cleanup evidence and final installed-host key provisioning remain separate gates.
