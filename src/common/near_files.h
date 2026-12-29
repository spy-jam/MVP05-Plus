#pragma once
// What to load in place of a file no archive has (src/game/missing_files.cpp): the names in the archives' directories, and
// the one nearest to the one missing.
#include <cstdint>
#include <set>
#include <string>
#include <vector>

namespace nearfiles {

// the names in the start of a BIG archive (its directory), small letters
std::vector<std::string> Names(const std::vector<uint8_t>& start);

// what to load for name (small letters): itself when it's there with the files that go with it, else the nearest of the
// same kind among names, "" for none. For letters, a number and the rest ("f031a.xsh") that's the same letters and rest
// with the nearest number, the lower of two as near (a uniform or number font: its club's "a" first, another letter last); for a face (g and four letters, five in MVP 06) the next in the
// alphabet, else the one before. A model is its .ord and .orl, and a player's own head (c) its .xsh too: they're only
// right together, so with one missing all of them are another's
std::string Instead(const std::set<std::string>& names, std::string name);

}  // namespace nearfiles
