#include <stdio.h>
#include <assert.h>
#include <stdlib.h>
#include <string.h>
#include "terminal.h"
int64_t esp_timer_get_time(void){return 1000000;}
uint32_t esp_random(void){return 123;}
size_t strlcpy(char *d,const char *s,size_t n){size_t k=strlen(s);if(n){size_t x=k<n-1?k:n-1;memcpy(d,s,x);d[x]=0;}return k;}
bool protocol_busy(void){return false;}
static int request_count;
static char last_operation[24];
static cJSON *last_request;
const char *protocol_operation(void){return last_operation;}
void protocol_send(cJSON *q,const char *op){request_count++;strlcpy(last_operation,op,sizeof(last_operation));cJSON_Delete(last_request);last_request=q;}
#include "../main/ui.c"
static uint16_t frame[320*480];
static uint16_t buffer[320*32];
static void capture(lv_display_t *d,const lv_area_t *a,uint8_t *pixels){
    for(int y=a->y1;y<=a->y2;y++)memcpy(frame+y*320+a->x1,pixels+(y-a->y1)*(a->x2-a->x1+1)*2,(a->x2-a->x1+1)*2);
    lv_display_flush_ready(d);
}
static void save(const char *name){render();lv_tick_inc(250);lv_timer_handler();lv_refr_now(NULL);for(uint32_t i=0;i<lv_obj_get_child_count(lv_screen_active());i++){lv_area_t a;lv_obj_get_coords(lv_obj_get_child(lv_screen_active(),i),&a);assert(a.x1>=0 && a.y1>=0 && a.x2<320 && a.y2<480);}
FILE *f=fopen(name,"wb");fwrite(frame,sizeof(frame),1,f);fclose(f);}
int main(void){
    lv_point_t p0=portrait_touch(0,0),p1=portrait_touch(479,0),p2=portrait_touch(0,319),p3=portrait_touch(479,319);
    assert(p0.x==0 && p0.y==479 && p1.x==0 && p1.y==0 && p2.x==319 && p2.y==479 && p3.x==319 && p3.y==0);
    lv_init();lv_display_t *d=lv_display_create(320,480);lv_display_set_color_format(d,LV_COLOR_FORMAT_RGB565);
    lv_display_set_buffers(d,buffer,NULL,sizeof(buffer),LV_DISPLAY_RENDER_MODE_PARTIAL);lv_display_set_flush_cb(d,capture);
    ui_init();ui_poll();assert(request_count==1);
    assert(lv_obj_get_child_count(lv_layer_top())==1);
    assert(lv_obj_has_flag(lv_obj_get_child(lv_layer_top(),0),LV_OBJ_FLAG_CLICKABLE));
    lv_refr_now(NULL);FILE *boot=fopen("boot-logo.raw","wb");fwrite(frame,sizeof(frame),1,boot);fclose(boot);
    lv_tick_inc(1000);lv_timer_handler();assert(lv_obj_get_child_count(lv_layer_top())==0);
    connected=true;
    catalog=cJSON_Parse("{\"users\":[{\"id\":\"synthetic\",\"name\":\"合成用户\"},{\"id\":\"synthetic2\",\"name\":\"合成品鉴者\"}],\"beans\":[{\"id\":\"synthetic-bean\",\"name\":\"合成示例豆\"}],\"tastes\":[\"默认\",\"酸一点\"]}");
    strcpy(user_id,"synthetic");strcpy(evaluator_id,user_id);strcpy(bean_id,"synthetic-bean");
    settings=cJSON_Parse("{\"prediction\":[2.8,1.2,3.1,1.7],\"adjustments\":[null,null,\"增加\",\"减少\"],\"candidates\":[{\"grind\":51,\"ratio\":15,\"temp\":91},{\"grind\":55,\"ratio\":15,\"temp\":91},{\"grind\":59,\"ratio\":15,\"temp\":91}],\"selected\":1}");candidate=1;
    page=USERS;save("users.raw");page=CONFIG;save("config.raw");mode=1;save("configure.raw");assert(step_candidate(0,-1)==0 && step_candidate(0,1)==2);mode=0;
    recipe=cJSON_Parse("{\"dose\":10,\"grind\":55,\"water\":150,\"temp\":91}");
    page=PREVIEW;save("recipe.raw");
    brew=cJSON_Parse("{\"number\":\"20261205-0001\",\"status\":\"brewing\",\"status_text\":\"冲煮中\"}");
    point_count=0;page=BREW;save("brew-empty.raw");
    page=FEEDBACK;scores[0]=23;scores[1]=11;scores[2]=34;save("feedback.raw");
    page=CONFIG;mode=1;candidate=1;render();
    lv_obj_t *root=lv_screen_active();lv_obj_update_layout(root);
    lv_obj_update_layout(root);
    for(uint32_t i=0;i<lv_obj_get_child_count(root);i++){
        lv_obj_t *obj=lv_obj_get_child(root,i);
        if(lv_obj_check_type(obj,&lv_button_class) && lv_obj_get_x(obj)==260 && lv_obj_get_y(obj)==204){lv_obj_send_event(obj,LV_EVENT_CLICKED,NULL);break;}
    }
    assert(candidate==2);
    lv_obj_update_layout(root);
    for(uint32_t i=0;i<lv_obj_get_child_count(root);i++){
        lv_obj_t *obj=lv_obj_get_child(root,i);
        if(lv_obj_check_type(obj,&lv_button_class) && lv_obj_get_y(obj)==428){lv_obj_send_event(obj,LV_EVENT_CLICKED,NULL);break;}
    }
    assert(strcmp(last_operation,"configure")==0);
    assert(num(cJSON_GetObjectItem(last_request,"parameters"),"grind")==59);
    assert(strcmp(str(last_request,"user_id"),"synthetic")==0);
    cJSON *reply=cJSON_Parse("{\"ok\":true,\"data\":{\"id\":\"synthetic-rec\",\"dose\":10,\"grind\":59,\"water\":150,\"temp\":91}}");
    ui_response(reply);cJSON_Delete(reply);assert(page==PREVIEW);
    lv_obj_update_layout(root);
    for(uint32_t i=0;i<lv_obj_get_child_count(root);i++){
        lv_obj_t *obj=lv_obj_get_child(root,i);
        if(lv_obj_check_type(obj,&lv_button_class) && lv_obj_get_y(obj)==428){lv_obj_send_event(obj,LV_EVENT_CLICKED,NULL);break;}
    }
    assert(strcmp(last_operation,"confirm")==0 && cJSON_IsTrue(cJSON_GetObjectItem(last_request,"confirmed")));
    assert(strcmp(str(last_request,"recommendation_id"),"synthetic-rec")==0);
    page=FEEDBACK;new_observation();render();
    assert(scores[0]==-1 && scores[3]==-1);
    lv_obj_update_layout(root);
    for(uint32_t i=0;i<lv_obj_get_child_count(root);i++){
        lv_obj_t *obj=lv_obj_get_child(root,i);
        if(lv_obj_check_type(obj,&lv_slider_class)){lv_obj_send_event(obj,LV_EVENT_PRESSED,NULL);assert(scores[0]==20);lv_slider_set_value(obj,13,LV_ANIM_OFF);lv_obj_send_event(obj,LV_EVENT_VALUE_CHANGED,NULL);break;}
    }
    assert(scores[0]==13 && scores[3]==-1);
    lv_obj_update_layout(root);
    for(uint32_t i=0;i<lv_obj_get_child_count(root);i++){
        lv_obj_t *obj=lv_obj_get_child(root,i);
        if(lv_obj_check_type(obj,&lv_button_class) && lv_obj_get_y(obj)==428 && lv_obj_get_x(obj)==12){lv_obj_send_event(obj,LV_EVENT_CLICKED,NULL);break;}
    }
    assert(strcmp(last_operation,"feedback")==0);
    cJSON *values=cJSON_GetObjectItem(last_request,"scores");
    assert(fabs(cJSON_GetNumberValue(cJSON_GetArrayItem(values,0))-1.3)<1e-6 && cJSON_IsNull(cJSON_GetArrayItem(values,3)));
    puts("Portrait layout, candidate editing, confirmation snapshot and missing slider feedback assertions passed.");
    return 0;
}
