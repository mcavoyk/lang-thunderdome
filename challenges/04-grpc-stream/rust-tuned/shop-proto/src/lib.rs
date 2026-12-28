//! Code generated from `proto/shop.proto` by `generator/codegen.sh`.
#![allow(dead_code, unused_imports, clippy::all)]

pub mod proto {
    pub mod arena {
        pub mod shop {
            pub mod v1 {
                include!("generated/arena.shop.v1.mod.rs");
            }
        }
    }
}
pub mod connect {
    include!("generated/shop.__connect.rs");
}
pub use proto::arena::shop::v1::*;
