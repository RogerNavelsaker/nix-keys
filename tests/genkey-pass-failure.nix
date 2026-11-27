{ pkgs, pog }:
let
  failedPass = pkgs.writeShellScriptBin "pass" ''
    echo "simulated pass insert failure" >&2
    exit 42
  '';
  testPkgs = pkgs // {
    pass = failedPass;
  };
  genkey = import ../scripts/genkey.nix {
    pkgs = testPkgs;
    inherit pog;
  };
in
pkgs.runCommand "genkey-does-not-publish-public-keys-on-pass-failure" { } ''
  set -eu
  work="$TMPDIR/work"
  mkdir -p "$work/private"
  cd "$work"

  run_case() {
    type="$1"
    name="$2"
    public_path="$3"

    if ${genkey}/bin/genkey "$type" "$name" > "$TMPDIR/$type.log" 2>&1; then
      echo "$type unexpectedly succeeded when pass failed" >&2
      exit 1
    fi
    if [ -e "$public_path" ]; then
      echo "$type published its public key despite the failed pass insert" >&2
      exit 1
    fi
  }

  run_case host test-host public/hosts/test-host/ssh_host_ed25519_key.pub
  run_case deploy test-host public/hosts/test-host/deploy_key_ed25519.pub
  run_case user test-user public/home/test-user/id_ed25519.pub

  if ${genkey}/bin/genkey flakehub obsolete-token > "$TMPDIR/flakehub.log" 2>&1; then
    echo "obsolete FlakeHub key type unexpectedly succeeded" >&2
    exit 1
  fi
  grep -q "Unknown type 'flakehub'" "$TMPDIR/flakehub.log"

  touch "$out"
''
