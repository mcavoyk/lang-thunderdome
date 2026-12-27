//! Usage: rust-codegen <schema.proto> <output folder>
use std::path::Path;

fn main() -> Result<(), Box<dyn std::error::Error>> {
    let args: Vec<String> = std::env::args().skip(1).collect();
    let [schema, out] = args.as_slice() else {
        return Err("usage: rust-codegen <schema.proto> <output folder>".into());
    };
    let include = Path::new(schema).parent().ok_or("the schema path has no folder")?;
    tonic_prost_build::configure()
        .build_client(false)
        .out_dir(out)
        .compile_protos(&[schema.as_ref()], &[include])?;
    Ok(())
}
