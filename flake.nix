# flake.nix
{
  description = "ISO key management tools for nixos-config";

  inputs = {
    nixpkgs.url = "github:NixOS/nixpkgs/nixos-unstable";
    flake-utils.url = "github:numtide/flake-utils";

    pog = {
      url = "github:jpetrucciani/pog";
      inputs.nixpkgs.follows = "nixpkgs";
    };

    git-hooks = {
      url = "github:cachix/git-hooks.nix";
      inputs.nixpkgs.follows = "nixpkgs";
    };
  };

  outputs =
    {
      nixpkgs,
      flake-utils,
      git-hooks,
      pog,
      ...
    }:
    flake-utils.lib.eachDefaultSystem (
      system:
      let
        pkgs = import nixpkgs { inherit system; };

        hooks = git-hooks.lib.${system}.run {
          src = ./.;
          hooks = import ./githooks.nix { inherit pkgs; };
        };

        scripts = import ./scripts {
          inherit pkgs;
          inherit (pog.packages.${system}) pog;
        };
      in
      {
        packages = scripts;
        apps = builtins.mapAttrs (name: package: {
          type = "app";
          program = "${package}/bin/${name}";
        }) scripts;
        checks = {
          pre-commit = hooks;
          genkey-pass-failure = import ./tests/genkey-pass-failure.nix {
            inherit pkgs;
            inherit (pog.packages.${system}) pog;
          };
          genkey-no-overwrite = import ./tests/genkey-no-overwrite.nix {
            inherit pkgs;
            inherit (pog.packages.${system}) pog;
          };
        };
        devShells.default = import ./shell.nix {
          inherit pkgs scripts;
        };
      }
    );
}
