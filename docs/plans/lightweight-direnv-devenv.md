# Nix-keys lightweight direnv/Devenv environment

## Goal
Make direnv+Devenv the normal nix-keys environment, expose existing key commands through lightweight flake apps, and prevent `genkey` from publishing public keys when private-key storage fails.

## Non-goals
- Do not change GPG trustdb/ownertrust, `.gpg-id`, encrypted `private/`, or any actual key/secret values.
- The user has deleted the three orphan public miniserver key files. Do not recreate them until pass encryption works; after trust is corrected, generate proper keypairs.
- Do not commit/push or execute any physical provisioning operation.
- Keep archive/inspection functionality available; move only heavyweight/unreferenced dependencies out of the routine environment.
- Do not use Flox or FlakeHub. Remove the obsolete FlakeHub-token `genkey` path; keep Nix/Cachix workflows.

## Context
- `flake.nix` creates a `pkgs.devshell.mkShell` through `shell.nix`; `shell.nix` unconditionally includes `libguestfs-with-appliance` and Ventoy. The locked libguestfs closure is about 6.3 GiB, while current `genkey` requires only OpenSSH, pass, GnuPG, and coreutils.
- `nix-keys/devenv.nix` currently has only generic workspace packages and no key command wrappers. `devenv.yaml` exists, but the repo has no `.envrc`.
- The existing README says `create disk`; current `scripts/create.nix` supports `archive`, `injection`, and `info` with `-H/--host`.
- User's failed `genkey host` attempts report GPG recipient trust failure. The initial attempts left only public files; the user has since deleted them. GPG trust must be fixed by the user after locally verifying the full fingerprint; the assistant must not change trustdb.
- User explicitly prefers direnv+Devenv and does not use Flox or FlakeHub.

## Blast radius
- `flake.nix`: export existing POG command derivations as `packages`/`apps`; use a lightweight shell fallback without the guestfs appliance/ Ventoy packages.
- `shell.nix`: keep only routine key-management/script package dependencies.
- `devenv.nix` and new `.envrc`: make the existing Devenv environment expose command wrappers and activate via direnv.
- `scripts/genkey.nix`: stop on failed `pass insert` before moving `.pub` into `public/` for host/deploy/user keys; remove obsolete FlakeHub token generation.
- `README.md`: document direnv/Devenv and current command syntax.

## Steps
1. Add explicit failure guards around `pass insert` in `scripts/genkey.nix`; ensure it exits before publishing a temporary public key if pass encryption fails, and remove FlakeHub token generation.
2. Export the existing generated script derivations as flake `packages`/`apps` so Devenv can call `nix run .#genkey`, `.#deploy`, etc. without entering the all-tools shell.
3. Remove unreferenced `ventoy` and `libguestfs-with-appliance` from the routine fallback shell; retain required per-command runtime tools.
4. Add Devenv wrappers for the current commands and a project `.envrc` using `use devenv`; keep user-added `devenv.nix` content and generated `.devenv` state.
5. Update README examples to the actual CLI and Devenv workflow; clarify that `create archive` materializes plaintext private keys while `create injection` carries encrypted pass-store data for the ISO recovery flow.
6. Re-read diffs and run targeted command/help/failure tests and flake checks. Measure the new shell closure to confirm the heavy guestfs appliance is absent.

## Verification
- Build each exported app, especially `.#genkey`.
- Run `devenv shell -- genkey --help` and `nix run .#genkey -- --help` without accessing the pass store.
- Exercise pass-insertion failure with a test-only failing `pass` executable; assert no public `.pub` is published and the unsupported FlakeHub key type is rejected.
- Run `nix flake check`/pre-commit checks and inspect closure size of the lightweight environment.
- Verify `libguestfs-with-appliance` and `ventoy` are absent from the default/Devenv closure; leave optional archive/inspection script dependencies available.

## Rollback
Revert only the new Devenv/app/shell/guard/docs changes. Preserve the existing generated miniserver public key files and all pre-existing staged/dirty repository state. Do not change GPG trust or delete encrypted key files.

## Open questions
- GPG ownertrust requires user confirmation after checking the full fingerprint against the YubiKey-backed primary key. The error's short recipient ID may be an encryption subkey ID; do not infer a mismatch without checking locally.
- The user must rerun host-key generation only after GPG encryption succeeds and verify pass-store entries before using the public keys as SOPS recipients. Do not generate or use a FlakeHub token.

### For Executor
Read order: this plan; current `nix-keys` git status/diffs; `flake.nix`, `shell.nix`, `devenv.nix`, `devenv.yaml`, `scripts/genkey.nix`, `scripts/default.nix`, `README.md`.
Assumed working state: preserve all existing changes; do not read actual key/secret values; do not commit/push.
Owned files: only the plan-listed nix-keys source/docs and new `.envrc`.
Verification commands: `nix build .#genkey`, `nix run .#genkey -- --help`, `devenv shell -- genkey --help`, the pass-failure test, `nix flake check`, and closure-size inspection.
