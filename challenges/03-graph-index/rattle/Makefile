# `make lib` builds Rattle's standard library, which build.sh needs, and `make tests` runs the unit
# tests, which `rattle build` cannot build. Both run Rattle's per-crate steps, without proofs.
MAKEFLAGS += -r
RATTLE_HOME ?= $(HOME)/dev/github.com/anthropics/rattle/rattle
LIBRARY := core os access heap global alloc std
comma := ,
space := $(subst ,, )
LC := --library-crates $(subst $(space),$(comma),$(LIBRARY))
LIB := target-lib
TEST := target-test

# Every crate that a crate uses, directly or not, in the order that `object` and `link` take them.
core_deps :=
os_deps := core
access_deps := core os
heap_deps := core os access
global_deps := core
alloc_deps := core global
std_deps := core os access heap global alloc
graph_core_deps := $(LIBRARY)
graph_index_deps := $(LIBRARY) graph_core

built = $(if $(filter $1,$(LIBRARY)),$(LIB),$(TEST))/$1.$2
each = $(foreach c,$1,$(call built,$c,$2))
uses = $(foreach c,$1,--interface $(call built,$c,rti) --codegen-interface $(call built,$c,rtc))

.DELETE_ON_ERROR:
.SECONDARY:
.PHONY: lib tests

lib: $(foreach e,rti rtc rtb rtg rts,$(call each,$(LIBRARY),$e))
tests: $(TEST)/graph_core.passed $(TEST)/graph_index.passed

# $1 crate, $2 folder, $3 root, $4 sources, $5 flags, $6 crates it names, $7 what `object` reads of
# the crates below it, $8 flags of `object`
define crate
$2/$1.rti $2/$1.rtc &: $4 $(call each,$6,rti) $(call each,$6,rtc)
	@mkdir -p $2
	rattle interface --crate-name $1 $(LC) $5 --output $2/$1.rti --codegen-output $2/$1.rtc $(call uses,$6) $3
$2/$1.rtb $2/$1.rtg &: $4 $(call each,$6,rti) $(call each,$6,rtc)
	@mkdir -p $2
	rattle bodies --crate-name $1 $(LC) $5 --output $2/$1.rtb --export-output $2/$1.rtg $(call uses,$6) $3
$2/$1.rts: $2/$1.rtb $(call each,$($1_deps),$7)
	rattle object --crate-name $1 $(LC) $8 --output $$@ $$< $(call each,$($1_deps),$7)
endef

# $1 crate, $2 root, $3 sources, $4 crates it names
define test
$(call crate,$1,$(TEST),$2,$3,--tests,$4,rtg,)
$(TEST)/$1.test-list: $3 $(call each,$4,rti) $(call each,$4,rtc)
	@mkdir -p $(TEST)
	rattle test-list --crate-name $1 $(LC) --tests --output $$@ $(call uses,$4) $2
$(TEST)/$1.harness.rtb: $(call each,$1 core std,rti) $(call each,$1 core std,rtc)
	rattle bodies --crate-name harness $(LC) --output $$@ --export-output $$@.rtg $(call uses,$1 core std) $(RATTLE_HOME)/bazel/harness/plain.rt
$(TEST)/$1.harness.rts: $(TEST)/$1.harness.rtb $(call each,$($1_deps) $1,rtg)
	rattle object --crate-name harness $(LC) --output $$@ $$< $(call each,$($1_deps) $1,rtg)
$(TEST)/$1.harness: $(call each,$($1_deps) $1,rts) $(TEST)/$1.harness.rts
	rattle link --unproved --crate-name harness --output $$@ $$^
$(TEST)/$1.passed: $(TEST)/$1.harness $(TEST)/$1.test-list
	bash $(RATTLE_HOME)/bazel/run_tests.sh $(TEST)/$1.harness $(TEST)/$1.harness $(TEST)/$1.test-list
	@touch $$@
endef

$(foreach c,$(LIBRARY),$(eval $(call crate,$c,$(LIB),$(RATTLE_HOME)/library/$c/src/lib.rt,,,$($c_deps),rtb,-O3)))
$(eval $(call test,graph_core,graph-core/src/lib.rs,$(wildcard graph-core/src/*.rs),core std))
$(eval $(call test,graph_index,graph-index/src/main.rs,$(wildcard graph-index/src/*.rs),graph_core core std))
