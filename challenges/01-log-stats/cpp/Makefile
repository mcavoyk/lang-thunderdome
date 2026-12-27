# Used by both C++ contenders; challenge.toml sets CXX, CXXFLAGS and OUT.
CXX ?= ftlc
CXXFLAGS ?= -O3
OUT ?= build
HEADER := third_party/unordered_dense/unordered_dense.h
ALL_CXXFLAGS := -std=c++20 -Wall -Wextra -pthread $(CXXFLAGS)
OBJS := $(OUT)/scan.o $(OUT)/stats.o $(OUT)/parser.o

.PHONY: app test
app: $(OUT)/log-stats

test: $(OUT)/tests
	$(OUT)/tests

$(OUT)/log-stats: $(OUT)/main.o $(OBJS)
	$(CXX) $(ALL_CXXFLAGS) $(LDFLAGS) $^ -o $@

$(OUT)/tests: $(OUT)/tests.o $(OBJS)
	$(CXX) $(ALL_CXXFLAGS) $(LDFLAGS) $^ -o $@

$(OUT)/%.o: %.cpp $(HEADER)
	@mkdir -p $(OUT)
	$(CXX) $(ALL_CXXFLAGS) -MMD -MP -c $< -o $@

$(HEADER): fetch_deps.sh
	./fetch_deps.sh
	@touch $@

-include $(wildcard $(OUT)/*.d)
