#!/usr/bin/env bash
# Regenerates all committed code generated from proto/shop.proto. Run after changing the schema.
set -euo pipefail
cd "$(dirname "$0")/.."

tools=$(mktemp -d)
trap 'rm -rf "$tools"' EXIT
GOBIN=$tools go install google.golang.org/protobuf/cmd/protoc-gen-go@v1.36.12
GOBIN=$tools go install google.golang.org/grpc/cmd/protoc-gen-go-grpc@v1.6.2

cat > "$tools/protoc" <<PROTOC
#!/usr/bin/env bash
exec uv run --frozen --project "$PWD/generator" python -m grpc_tools.protoc "\$@"
PROTOC
chmod +x "$tools/protoc"

PATH=$tools:$PATH protoc -I proto \
  --go_out=go --go_opt=module=grpc-stream \
  --go-grpc_out=go --go-grpc_opt=module=grpc-stream \
  shop.proto

PROTOC=$tools/protoc CARGO_TARGET_DIR=$tools/target cargo run --quiet --locked --manifest-path generator/rust-codegen/Cargo.toml -- \
  proto/shop.proto rust/shop-proto/src/generated

# buffa's generator must match the buffa version in rust-tuned/Cargo.lock.
cargo install --quiet --locked --root "$tools" --target-dir "$tools/target" protoc-gen-buffa@0.9.2
cargo install --quiet --locked --root "$tools" --target-dir "$tools/target" connectrpc-codegen@0.10.0
mkdir "$tools/connect-out"
PATH=$tools/bin:$PATH "$tools/protoc" -I proto \
  --buffa_out=rust-tuned/shop-proto/src/generated --buffa_opt=views=true \
  --connect-rust_out="$tools/connect-out" --connect-rust_opt=buffa_module=crate::proto \
  shop.proto
# Both generators write an arena.shop.v1.mod.rs. The library includes the service file itself.
cp "$tools/connect-out/shop.__connect.rs" rust-tuned/shop-proto/src/generated/

# protoc must match the protobuf library that cpp/fetch_deps.sh fetches.
curl -fsSL -o "$tools/protoc.zip" \
  https://github.com/protocolbuffers/protobuf/releases/download/v21.12/protoc-21.12-linux-x86_64.zip
echo "3a4c1e5f2516c639d3079b1586e703fc7bcfa2136d58bda24d1d54f949c315e8  $tools/protoc.zip" | sha256sum --check --quiet
unzip -q "$tools/protoc.zip" -d "$tools/protoc21"
"$tools/protoc21/bin/protoc" -I proto --cpp_out=cpp/shop_pb shop.proto

# Blood's generator is not part of its installation, so build it from the same release.
git clone --quiet --depth 1 --branch v0.0.25 -c advice.detachedHead=false \
  https://github.com/anomalyco/blood.git "$tools/blood"
(cd "$tools/blood" && "${BLOOD:-$HOME/.blood/bin/blood}" build bproto.main -o "$tools/bproto")
"$tools/bproto" generate --proto-path proto --out "$tools/blood-out" shop.proto
cp "$tools/blood-out/shop.pb.blood" blood/shop.pb.blood
