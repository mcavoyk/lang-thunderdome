# Used by both C++ contenders; challenge.toml sets CC, CXX, CXXFLAGS, OUT and DEPS.
CC ?= ftlc
CXX ?= ftlc
CXXFLAGS ?= -O3
OUT ?= build
# The libraries, always optimized and shared by the release and dev builds.
DEPS ?= deps
NGHTTP2 := third_party/nghttp2/lib
PROTOBUF := third_party/protobuf/src
DEP_FLAGS := -O3 -DNDEBUG -pthread -w
NGHTTP2_FLAGS := -DNGHTTP2_STATICLIB -DHAVE_ARPA_INET_H -DHAVE_NETINET_IN_H -DHAVE_CLOCK_GETTIME

# NDEBUG must match the libraries: protobuf's headers depend on it, and ftlc checks at link time.
ALL_CXXFLAGS := -std=c++20 -Wall -Wextra -pthread -DNDEBUG -DNGHTTP2_STATICLIB $(CXXFLAGS) \
	-isystem $(NGHTTP2)/includes -isystem $(PROTOBUF) -isystem shop_pb
OBJS := $(OUT)/server.o $(OUT)/shop.o $(OUT)/core.o $(OUT)/shop.pb.o

.PHONY: app test deps
app: $(OUT)/shop-server

test: $(OUT)/tests
	$(OUT)/tests

$(OUT)/shop-server: $(OUT)/main.o $(OBJS) $(DEPS)/libdeps.a
	$(CXX) $(ALL_CXXFLAGS) $(LDFLAGS) $^ -o $@

$(OUT)/tests: $(OUT)/tests.o $(OUT)/core.o
	$(CXX) $(ALL_CXXFLAGS) $(LDFLAGS) $^ -o $@

$(OUT)/%.o: %.cpp
	@mkdir -p $(OUT)
	$(CXX) $(ALL_CXXFLAGS) -MD -MP -c $< -o $@

$(OUT)/shop.pb.o: shop_pb/shop.pb.cc
	@mkdir -p $(OUT)
	$(CXX) $(ALL_CXXFLAGS) -w -MD -MP -c $< -o $@

# These include the libraries' headers, which are fetched along with the sources.
$(OUT)/main.o $(OUT)/server.o $(OUT)/shop.o $(OUT)/shop.pb.o: | $(DEPS)/libdeps.a

deps: $(DEPS)/libdeps.a

# The sources can only be listed once they have been fetched, so a second make builds them.
$(DEPS)/libdeps.a: fetch_deps.sh protobuf.patch Makefile
	./fetch_deps.sh
	+$(MAKE) $(DEPS)/built.a BUILD_DEPS=1
	mv $(DEPS)/built.a $@

ifdef BUILD_DEPS
# protobuf's own list of its library sources, which leaves out its tests and compiler.
PROTOBUF_SRCS := $(shell sed -n 's|.*{protobuf_SOURCE_DIR}/src/\(.*\.cc\)$$|\1|p' \
	third_party/protobuf/cmake/libprotobuf-lite.cmake third_party/protobuf/cmake/libprotobuf.cmake)
DEP_OBJS := $(PROTOBUF_SRCS:%.cc=$(DEPS)/protobuf/%.o) \
	$(patsubst $(NGHTTP2)/%.c,$(DEPS)/nghttp2/%.o,$(wildcard $(NGHTTP2)/*.c))

$(DEPS)/built.a: $(DEP_OBJS)
	rm -f $@
	ar rcs $@ $^

$(DEPS)/protobuf/%.o: $(PROTOBUF)/%.cc
	@mkdir -p $(@D)
	$(CXX) -std=c++20 $(DEP_FLAGS) -DHAVE_PTHREAD -I$(PROTOBUF) -c $< -o $@

$(DEPS)/nghttp2/%.o: $(NGHTTP2)/%.c
	@mkdir -p $(@D)
	$(CC) $(DEP_FLAGS) $(NGHTTP2_FLAGS) -I$(NGHTTP2)/includes -c $< -o $@
endif

-include $(wildcard $(OUT)/*.d)
