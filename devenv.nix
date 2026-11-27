{ pkgs, ... }:
{
  imports = [ /workspace/common/main/devenv.nix ];

  packages = with pkgs; [
    coreutils
    curl
    fish
    git
    gnupg
    jq
    nix
    openssh
    pass
    python3
    ripgrep
    tailscale
  ];

  scripts = {
    genkey.exec = ''exec nix run .#genkey -- "$@"'';
    deploy.exec = ''exec nix run .#deploy -- "$@"'';
    create.exec = ''exec nix run .#create -- "$@"'';
    inspect.exec = ''exec nix run .#inspect -- "$@"'';
    list.exec = ''exec nix run .#list -- "$@"'';
    show.exec = ''exec nix run .#show -- "$@"'';
    stage-host-identity.exec = ''exec fish "$PWD/scripts/stage-host-identity.fish" "$@"'';
    cleanup-host-identity.exec = ''exec fish "$PWD/scripts/cleanup-host-identity.fish" "$@"'';
    install-host-identity.exec = ''exec python3 "$PWD/scripts/host-identity-lifecycle.py" install "$@"'';
    onboard-host-identity.exec = ''exec python3 "$PWD/scripts/host-identity-lifecycle.py" onboard "$@"'';
    update-host-identity.exec = ''exec python3 "$PWD/scripts/host-identity-lifecycle.py" update "$@"'';
    verify-host-identity.exec = ''exec python3 "$PWD/scripts/host-identity-lifecycle.py" verify "$@"'';
    remove-host-identity.exec = ''exec python3 "$PWD/scripts/host-identity-lifecycle.py" remove "$@"'';
    retire-host-identity.exec = ''exec python3 "$PWD/scripts/host-identity-lifecycle.py" retire "$@"'';
    menu.exec = ''
      cat <<'EOF'
      SSH key commands (Devenv + flake apps)

      genkey <host|deploy|user> <name>
      deploy <add|remove|list> ...
      create --host <hostname> [--users <list>] [--output <file>] <archive|injection|info>
      inspect <file>
      list
      show <host|user> <name>
      stage-host-identity <host>  Stage a pass-managed host key under /run
      cleanup-host-identity <stage-dir>
      install-host-identity <host> <user@tailscale-host> [--persistent]  Install only if destination is empty
      onboard-host-identity <host> <user@tailscale-host> [--persistent] Replace generated key with confirmation
      update-host-identity <old-host> <new-host> <user@tailscale-host> [--persistent]
      verify-host-identity <host> <user@tailscale-host> [--persistent]
      remove-host-identity <host> <user@tailscale-host> [--persistent]
      retire-host-identity <old-host>  Remove only its local nix-keys files after rotation
      EOF
    '';
  };

  enterShell = ''
    export PASSWORD_STORE_DIR="$PWD/private"
  '';
}
