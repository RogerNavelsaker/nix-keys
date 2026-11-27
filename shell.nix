{ pkgs, scripts }:
pkgs.mkShell {
  name = "nix-keys";

  packages = [
    pkgs.nix
    pkgs.openssh
    pkgs.pass
    pkgs.gnupg
  ]
  ++ builtins.attrValues scripts;

  shellHook = ''
    export PASSWORD_STORE_DIR="$PWD/private"
  '';
}
