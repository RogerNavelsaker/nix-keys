# scripts/genkey.nix
{ pkgs, pog }:

pog.pog {
  name = "genkey";
  version = "3.0.0";
  description = "Generate SSH keys and store them in pass";

  arguments = [
    {
      name = "type";
      description = "key type: host, deploy, or user";
    }
    {
      name = "name";
      description = "hostname or username";
    }
  ];

  runtimeInputs = with pkgs; [
    openssh
    coreutils
    pass
    gnupg
  ];

  script = helpers: ''
    TYPE="$1"
    NAME="$2"

    export PASSWORD_STORE_DIR="$PWD/private"

    if ${helpers.var.empty "TYPE"}; then
      die "Error: Type required (host, deploy, or user)"
    fi

    if ${helpers.var.empty "NAME"}; then
      die "Error: Name required"
    fi

    # Create temp directory for key generation
    TEMP_DIR=$(mktemp -d)
    trap 'rm -rf $TEMP_DIR' EXIT

    case "$TYPE" in
      host)
        case "$NAME" in
          *[!a-z0-9-]*|-*) die "Error: Host key name must use lowercase letters, digits, and hyphens, and start with a letter or digit" ;;
        esac

        PUB_DIR="public/hosts/$NAME"
        PASS_PATH="hosts/$NAME/ssh_host_ed25519_key"
        PASS_FILE="private/$PASS_PATH.gpg"
        PUB_FILE="$PUB_DIR/ssh_host_ed25519_key.pub"
        KEY_FILE="$TEMP_DIR/ssh_host_ed25519_key"

        if [ -e "$PASS_FILE" ] || [ -L "$PASS_FILE" ] || [ -e "$PUB_FILE" ] || [ -L "$PUB_FILE" ]; then
          die "Host identity already exists for '$NAME'; choose a new name for rotation"
        fi

        mkdir -p "$PUB_DIR"

        green "Generating SSH host key for: $NAME"
        ssh-keygen -t ed25519 -f "$KEY_FILE" -N "" -C "root@$NAME"

        cyan "Storing private key in pass (requires Yubikey)..."
        if ! pass insert -m "$PASS_PATH" < "$KEY_FILE"; then
          die "Failed to store private key in pass; refusing to publish its public key"
        fi

        mv "$KEY_FILE.pub" "$PUB_DIR/ssh_host_ed25519_key.pub"
        chmod 644 "$PUB_DIR/ssh_host_ed25519_key.pub"

        echo ""
        green "✓ SSH host key generated"
        echo "  Private: pass show $PASS_PATH"
        echo "  Public:  $PUB_DIR/ssh_host_ed25519_key.pub"
        echo ""
        cyan "Public key:"
        cat "$PUB_DIR/ssh_host_ed25519_key.pub"
        ;;

      deploy)
        PUB_DIR="public/hosts/$NAME"
        PASS_PATH="hosts/$NAME/deploy_key_ed25519"
        KEY_FILE="$TEMP_DIR/deploy_key_ed25519"

        mkdir -p "$PUB_DIR"

        green "Generating deploy key for: $NAME"
        ssh-keygen -t ed25519 -f "$KEY_FILE" -N "" -C "deploy@$NAME"

        cyan "Storing private key in pass (requires Yubikey)..."
        if ! pass insert -m "$PASS_PATH" < "$KEY_FILE"; then
          die "Failed to store deploy key in pass; refusing to publish its public key"
        fi

        mv "$KEY_FILE.pub" "$PUB_DIR/deploy_key_ed25519.pub"
        chmod 644 "$PUB_DIR/deploy_key_ed25519.pub"

        echo ""
        green "✓ Deploy key generated"
        echo "  Private: pass show $PASS_PATH"
        echo "  Public:  $PUB_DIR/deploy_key_ed25519.pub"
        echo ""
        cyan "Public key (add to GitHub repo):"
        cat "$PUB_DIR/deploy_key_ed25519.pub"
        echo ""
        cyan "Upload to GitHub:"
        echo "  deploy add $NAME <owner/repo>"
        ;;

      user)
        PUB_DIR="public/home/$NAME"
        PASS_PATH="home/$NAME/id_ed25519"
        KEY_FILE="$TEMP_DIR/id_ed25519"

        mkdir -p "$PUB_DIR"

        green "Generating SSH key for user: $NAME"
        ssh-keygen -t ed25519 -f "$KEY_FILE" -N "" -C "$NAME@nixos"

        cyan "Storing private key in pass (requires Yubikey)..."
        if ! pass insert -m "$PASS_PATH" < "$KEY_FILE"; then
          die "Failed to store user key in pass; refusing to publish its public key"
        fi

        mv "$KEY_FILE.pub" "$PUB_DIR/id_ed25519.pub"
        chmod 644 "$PUB_DIR/id_ed25519.pub"

        echo ""
        green "✓ User SSH key generated"
        echo "  Private: pass show $PASS_PATH"
        echo "  Public:  $PUB_DIR/id_ed25519.pub"
        echo ""
        cyan "Public key:"
        cat "$PUB_DIR/id_ed25519.pub"
        ;;

      *)
        die "Error: Unknown type '$TYPE'. Valid types: host, deploy, user"
        ;;
    esac
  '';
}
