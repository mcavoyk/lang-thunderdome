#pragma once

#include "stats.hpp"

#include <string>

// Reads every file in `folder`. On failure, returns false and sets `error`.
bool scan_folder(const char* folder, Stats& total, std::string& error);
