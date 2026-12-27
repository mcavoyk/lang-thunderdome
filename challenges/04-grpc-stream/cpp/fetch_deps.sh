#!/usr/bin/env sh
# Fetches the pinned library sources. Does nothing if they are already there.
set -eu
cd "$(dirname "$0")"
mkdir -p third_party
rm -rf third_party/tmp.*

fetch() { # <folder> <url> <sha256>
    stamp="$3 $(sha256sum < protobuf.patch)"
    if [ "$(cat "third_party/$1/.stamp" 2>/dev/null)" = "$stamp" ]; then
        return
    fi
    tmp=$(mktemp -d third_party/tmp.XXXXXX)
    curl -fsSL "$2" -o "$tmp/archive"
    if ! echo "$3  $tmp/archive" | sha256sum --check --status; then
        echo "$1 does not match its pinned SHA-256" >&2
        exit 1
    fi
    mkdir "$tmp/src"
    tar -xf "$tmp/archive" -C "$tmp/src" --strip-components=1
    if [ "$1" = protobuf ]; then
        patch -s -p1 -d "$tmp/src" < protobuf.patch
    fi
    echo "$stamp" > "$tmp/src/.stamp"
    rm -rf "third_party/$1"
    mv "$tmp/src" "third_party/$1"
    rm -rf "$tmp"
}

fetch nghttp2 https://github.com/nghttp2/nghttp2/releases/download/v1.72.0/nghttp2-1.72.0.tar.xz \
    19c0d906518f5bdd83d15a682380c5feada51af719ba80060d0d8b770ee7ef6e
fetch protobuf https://github.com/protocolbuffers/protobuf/releases/download/v21.12/protobuf-cpp-3.21.12.tar.gz \
    4eab9b524aa5913c6fffb20b2a8abf5ef7f95a80bc0701f3a6dbb4c607f73460
