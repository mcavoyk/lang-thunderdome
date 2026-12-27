#!/usr/bin/env bash
# Regenerates the committed Go and Rust code from proto/shop.proto. Run after changing the schema.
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
