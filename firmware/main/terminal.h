#pragma once
#include "lvgl.h"
#include "cJSON.h"
extern const lv_font_t font_cn;
extern const lv_font_t font_mono_18;
extern const lv_font_t font_mono_34;
void board_init(void);
void ui_init(void);
void ui_boot_logo(void);
void ui_response(cJSON *message);
void ui_poll(void);
void protocol_send(cJSON *message, const char *operation);
const char *protocol_operation(void);
bool protocol_busy(void);
static inline lv_point_t portrait_touch(int x,int y){
    return (lv_point_t){.x=LV_CLAMP(0,y,319),.y=479-LV_CLAMP(0,x,479)};
}
