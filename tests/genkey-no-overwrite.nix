{ pkgs, pog }:
let
  fakePass = pkgs.writeShellScriptBin "pass" ''
    echo called >> "$TEST_MARKER"
    exit 99
  '';
  fakeOpenSSH = pkgs.writeShellScriptBin "ssh-keygen" ''
    echo called >> "$TEST_MARKER"
    exit 99
  '';
  testPkgs = pkgs // {
    pass = fakePass;
    openssh = fakeOpenSSH;
    gnupg = fakePass;
  };
  genkey = import ../scripts/genkey.nix {
    pkgs = testPkgs;
    inherit pog;
  };
in
pkgs.runCommand "genkey-refuses-existing-host-identities" { } ''
  set -eu
  work="$TMPDIR/work"
  export TEST_MARKER="$TMPDIR/unexpected-tool-called"
  mkdir -p "$work/private/hosts/private-only"
  mkdir -p "$work/public/hosts/public-only"
  touch "$work/private/hosts/private-only/ssh_host_ed25519_key.gpg"
  touch "$work/public/hosts/public-only/ssh_host_ed25519_key.pub"
  cd "$work"

  for host in private-only public-only; do
    if ${genkey}/bin/genkey host "$host" > "$TMPDIR/$host.log" 2>&1; then
      echo "genkey unexpectedly replaced existing identity: $host" >&2
      exit 1
    fi
    grep -q "already exists" "$TMPDIR/$host.log"
  done

  if ${genkey}/bin/genkey host ../escaped > "$TMPDIR/invalid.log" 2>&1; then
    echo "genkey unexpectedly accepted a path-traversing host name" >&2
    exit 1
  fi
  grep -q "Host key name must" "$TMPDIR/invalid.log"
  if [ -e "$work/public/escaped" ]; then
    echo "genkey created a path outside its host-key directory" >&2
    exit 1
  fi

  if [ -e "$TEST_MARKER" ]; then
    echo "genkey invoked a key tool before refusing invalid or existing identities" >&2
    exit 1
  fi

  touch "$out"
''
