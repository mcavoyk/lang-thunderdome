#!/bin/sh
# Builds the program without proofs: ./build.sh --output FILE [OPTION]...
# `make lib` has to have built the standard library.
exec rattle build --unproved --crate-name graph_index --library-crates core,os,access,heap,global,alloc,std "$@" \
    core=target-lib/core.rti \
    os=target-lib/os.rti,core \
    access=target-lib/access.rti,core,os \
    heap=target-lib/heap.rti,core,access,os \
    global=target-lib/global.rti,core \
    alloc=target-lib/alloc.rti,core,global \
    std=target-lib/std.rti,core,access,alloc,global,heap,os \
    graph_core=graph-core/src/lib.rs,core,std \
    graph_index=graph-index/src/main.rs,graph_core,core,std
