#!/bin/sh
# Builds the program without proofs: ./build.sh --output FILE [OPTION]...
# `make lib` has to have built the standard library.
exec rattle build --unproved --crate-name log_stats --library-crates core,os,access,heap,global,alloc,std "$@" \
    core=target-lib/core.rti \
    os=target-lib/os.rti,core \
    access=target-lib/access.rti,core,os \
    heap=target-lib/heap.rti,core,access,os \
    global=target-lib/global.rti,core \
    alloc=target-lib/alloc.rti,core,global \
    std=target-lib/std.rti,core,access,alloc,global,heap,os \
    log_core=log-core/src/lib.rs,core,std \
    log_stats=log-stats/src/main.rs,log_core,core,std
