#pragma once
#include <cstdlib>
#define MALLOC_CAP_SPIRAM 0
#define MALLOC_CAP_INTERNAL 0
#define MALLOC_CAP_8BIT 0
#define heap_caps_malloc(n, c) malloc(n)
#define heap_caps_calloc(k, n, c) calloc(k, n)
inline void heap_caps_free(void *p) { free(p); }
