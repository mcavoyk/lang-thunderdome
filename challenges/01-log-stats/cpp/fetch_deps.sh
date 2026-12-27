#!/usr/bin/env sh
# Fetches the pinned hash map headers. Does nothing if they are already there.
set -eu

VERSION="v5.5.0"
DIR="third_party/unordered_dense"

fetch() {
    if [ -f "$DIR/$1" ] && echo "$2  $DIR/$1" | sha256sum --check --status; then
        return
    fi
    curl -fsSL "https://raw.githubusercontent.com/martinus/unordered_dense/$VERSION/include/ankerl/$1" -o "$DIR/$1.part"
    if ! echo "$2  $DIR/$1.part" | sha256sum --check --status; then
        echo "$1 $VERSION does not match its pinned SHA-256" >&2
        exit 1
    fi
    mv "$DIR/$1.part" "$DIR/$1"
}

mkdir -p "$DIR"
fetch stl.h d569ee218d459d2b4c866e4d657ee2ec18500371a060f59496d1f477ecd4549b
fetch unordered_dense.h 09a5cbe128868a864b624a249bd220a8dff81698072ebf0bffc173d56d233f1d
