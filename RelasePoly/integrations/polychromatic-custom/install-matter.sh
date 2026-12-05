#!/bin/sh
# Install a private Matter controller alongside the user-local Polychromatic build.
set -eu
umask 077
case "$(uname -m)" in
    x86_64) arch=x64 ;;
    aarch64) arch=arm64 ;;
    *) echo "Unsupported Node architecture" >&2; exit 1 ;;
esac
dir="$HOME/.local/share/polychromatic-matter"
version=v24.22.3
archive="node-$version-linux-$arch.tar.xz"
url="https://nodejs.org/dist/$version"
mkdir -p "$dir/runtime"
tmp=$(mktemp -d)
trap 'rm -rf "$tmp"' EXIT
(
    cd "$tmp"
    curl -fsSLO "$url/$archive"
    curl -fsSLo sums "$url/SHASUMS256.txt"
    awk -v file="$archive" '$2==file' sums | sha256sum --check -
    tar -xJf "$archive" -C "$dir/runtime" --strip-components=1
)
PATH="$dir/runtime/bin:$PATH" npm install --prefix "$dir" --no-fund --no-audit --save-exact matter-server@1.6.0 ws@8.23.0
install -Dm644 "$(dirname "$0")/polychromatic-matter.service" "$HOME/.config/systemd/user/polychromatic-matter.service"
systemctl --user daemon-reload
systemctl --user enable --now polychromatic-matter
