#!/usr/bin/env sh
set -eu

SIMDJSON_VER="v5.5.0"
LLHTTP_VER="v9.5.0"

mkdir -p third_party/simdjson third_party/llhttp

if [ ! -f third_party/simdjson/simdjson.h ] || [ ! -f third_party/simdjson/simdjson.cpp ]; then
    echo "Fetching simdjson ${SIMDJSON_VER}..."
    curl -fsSL "https://github.com/simdjson/simdjson/releases/download/${SIMDJSON_VER}/simdjson.h" -o third_party/simdjson/simdjson.h
    curl -fsSL "https://github.com/simdjson/simdjson/releases/download/${SIMDJSON_VER}/simdjson.cpp" -o third_party/simdjson/simdjson.cpp
fi

if [ ! -f third_party/llhttp/llhttp.h ] || [ ! -f third_party/llhttp/llhttp.c ]; then
    echo "Fetching llhttp release/${LLHTTP_VER}..."
    tmp=$(mktemp -d)
    trap 'rm -rf "$tmp"' EXIT
    curl -fsSL "https://github.com/nodejs/llhttp/archive/refs/tags/release/${LLHTTP_VER}.tar.gz" | tar -xz -C "$tmp"
    cp "$tmp/llhttp-release-${LLHTTP_VER}/include/llhttp.h" third_party/llhttp/
    cp "$tmp/llhttp-release-${LLHTTP_VER}/src/llhttp.c" \
       "$tmp/llhttp-release-${LLHTTP_VER}/src/api.c" \
       "$tmp/llhttp-release-${LLHTTP_VER}/src/http.c" third_party/llhttp/
fi
