#ifndef LV_CONF_H
#define LV_CONF_H
#define LV_COLOR_DEPTH 16
#define LV_USE_STDLIB_MALLOC LV_STDLIB_CLIB
#define LV_USE_STDLIB_STRING LV_STDLIB_CLIB
#define LV_USE_STDLIB_SPRINTF LV_STDLIB_CLIB
#define LV_DEF_REFR_PERIOD 16
#define LV_USE_OS LV_OS_NONE
// Die haeufigsten Zeichenschritte liegen im schnellen Speicher
#ifndef __ASSEMBLY__
#include <esp_attr.h>
#endif
#define LV_ATTRIBUTE_FAST_MEM IRAM_ATTR
#define LV_USE_LOG 0
#define LV_THEME_DEFAULT_DARK 1
#define LV_FONT_MONTSERRAT_16 1
#define LV_FONT_DEFAULT &lv_font_montserrat_16
#define LV_USE_SNAPSHOT 1
#endif
