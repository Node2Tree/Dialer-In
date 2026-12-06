#include "terminal.h"

static lv_obj_t *stroke(lv_obj_t *parent,int x,int y,int w,int h,uint32_t ink){
    lv_obj_t *obj=lv_obj_create(parent);lv_obj_remove_style_all(obj);
    lv_obj_set_pos(obj,x,y);lv_obj_set_size(obj,w,h);
    lv_obj_set_style_bg_color(obj,lv_color_hex(ink),0);
    lv_obj_set_style_bg_opa(obj,LV_OPA_COVER,0);
    lv_obj_remove_flag(obj,LV_OBJ_FLAG_CLICKABLE|LV_OBJ_FLAG_SCROLLABLE);
    return obj;
}

static void finish(lv_timer_t *timer){lv_obj_delete(lv_timer_get_user_data(timer));}

void ui_boot_logo(void){
    lv_obj_t *cover=lv_obj_create(lv_layer_top());lv_obj_remove_style_all(cover);
    lv_obj_set_pos(cover,0,0);lv_obj_set_size(cover,320,480);
    lv_obj_set_style_bg_color(cover,lv_color_hex(0x080b0b),0);
    lv_obj_set_style_bg_opa(cover,LV_OPA_COVER,0);
    lv_obj_add_flag(cover,LV_OBJ_FLAG_CLICKABLE);
    lv_obj_remove_flag(cover,LV_OBJ_FLAG_SCROLLABLE);
    lv_obj_t *outline=stroke(cover,125,150,70,62,0x080b0b);
    lv_obj_set_style_border_width(outline,4,0);
    lv_obj_set_style_border_color(outline,lv_color_hex(0xe8eceb),0);
    stroke(cover,145,166,30,6,0xff8c32);
    stroke(cover,169,166,6,26,0xff8c32);
    stroke(cover,145,186,30,6,0xff8c32);
    stroke(cover,117,220,88,4,0xff8c32);
    lv_obj_t *name=lv_label_create(cover);
    lv_obj_set_style_text_font(name,&font_mono_34,0);
    lv_obj_set_style_text_color(name,lv_color_hex(0xe8eceb),0);
    lv_label_set_text(name,"DIALER-IN");
    lv_obj_align(name,LV_ALIGN_TOP_MID,0,258);
    lv_timer_t *timer=lv_timer_create(finish,900,cover);
    lv_timer_set_repeat_count(timer,1);
}
