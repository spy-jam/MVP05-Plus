#pragma once
#include <cstdint>
namespace seasonend {
// a save was just written into its buffer, or read from it (0x1C9410's arguments)
void Saved(uint32_t buffer, uint32_t size, uint32_t parts, uint32_t skip);
}
