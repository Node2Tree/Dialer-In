#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <stdint.h>
#include <math.h>
#include "terminal.h"
#include "esp_timer.h"
#include "esp_random.h"

enum {USERS,CONFIG,CHOICE,PREVIEW,BREW,FEEDBACK,HISTORY};
enum {BACK=1,SELECT_USER,SET_MODE,BEANS,TASTES,NEXT,START,CANCEL,RATE,NEW_CUP,RECORDS,OPEN_RECORD,EVALUATORS,OBSERVATIONS,SAVE,SCORE,LIKE,DIRECTION,CHOICE_ITEM,PAGE_PREV,PAGE_NEXT,PARAM};
enum {CH_BEAN,CH_TASTE,CH_EVALUATOR,CH_OBSERVATION,CH_DIRECTION};
static int page=USERS,return_page,choice_kind,choice_dimension,list_page;
static int mode=0,taste=0;
static char user_id[40],bean_id[40],evaluator_id[40],observation_id[64],notice[160];
static cJSON *catalog,*recipe,*brew,*history,*observations,*settings;
static int candidate;
static lv_obj_t *score_labels[5];
static bool connected,saved,awaiting_observations;
static int64_t last_response,last_poll;
static int scores[5]={-1,-1,-1,-1,-1},directions[4];
static const char *labels[]={"酸","苦","浓","涩"};
static const char *direction_names[]={"—","减少","保持","增加"};
static const char *direction_values[]={"","减少","不变","增加"};
static lv_obj_t *plot,*weights,*activity;
static int64_t busy_since;
static float ts[480],ws[480],cs[480],last_water=-1,last_coffee=-1;
static int point_count,since;
static float last_point=-1;
static void render(void);
static void action(lv_event_t *event);

static const char *str(cJSON *q,const char *key){cJSON *v=cJSON_GetObjectItem(q,key);return cJSON_IsString(v)?v->valuestring:"";}
static double num(cJSON *q,const char *key){return cJSON_GetNumberValue(cJSON_GetObjectItem(q,key));}
static cJSON *array(const char *key){return cJSON_GetObjectItem(catalog,key);}
static const char *person_name(const char *id){cJSON *r=NULL;cJSON_ArrayForEach(r,array("users"))if(strcmp(str(r,"id"),id)==0)return str(r,"name");return "用户";}
static bool person_exists(const char *id){cJSON *u=NULL;cJSON_ArrayForEach(u,array("users"))if(strcmp(str(u,"id"),id)==0)return true;return false;}
static bool sensory_only(void){
    if(cJSON_IsTrue(cJSON_GetObjectItem(brew,"sensory_only")))return true;
    cJSON *u=NULL;cJSON_ArrayForEach(u,array("users"))if(strcmp(str(u,"id"),evaluator_id)==0)return cJSON_IsTrue(cJSON_GetObjectItem(u,"anonymous"));
    return false;
}
static const char *bean_name(void){cJSON *r=NULL;cJSON_ArrayForEach(r,array("beans"))if(strcmp(str(r,"id"),bean_id)==0)return str(r,"name");return "豆子";}
static const char *taste_name(int i){cJSON *r=cJSON_GetArrayItem(array("tastes"),i);return cJSON_IsString(r)?r->valuestring:"默认";}
static lv_color_t color(uint32_t value){return lv_color_hex(value);}
static void replace(cJSON **target,cJSON *value){cJSON_Delete(*target);*target=cJSON_Duplicate(value,true);}
static void request(cJSON *q,const char *op){if(protocol_busy()){cJSON_Delete(q);return;}protocol_send(q,op);last_poll=esp_timer_get_time();}
static cJSON *object(void){return cJSON_CreateObject();}
static void field(cJSON *q,const char *key,const char *value){cJSON_AddStringToObject(q,key,value);}
static void context(cJSON *q){field(q,"user_id",user_id);field(q,"bean_id",bean_id);field(q,"mode",mode?"鉴定":"口味");}
static void new_observation(void){snprintf(observation_id,sizeof(observation_id),"%08lx%08lx",(unsigned long)esp_random(),(unsigned long)esp_random());for(int i=0;i<5;i++)scores[i]=-1;memset(directions,0,sizeof(directions));saved=false;}

static lv_obj_t *text(const char *value,int x,int y,int w,int h,uint32_t foreground){
    lv_obj_t *label=lv_label_create(lv_screen_active());
    lv_label_set_text(label,value);
    lv_label_set_long_mode(label,LV_LABEL_LONG_DOT);
    lv_obj_set_pos(label,x,y);lv_obj_set_size(label,w,h);
    lv_obj_set_style_text_color(label,color(foreground),0);
    return label;
}

static lv_obj_t *rule(int x,int y,int w,int h,uint32_t ink){
    lv_obj_t *r=lv_obj_create(lv_screen_active());lv_obj_remove_style_all(r);
    lv_obj_set_pos(r,x,y);lv_obj_set_size(r,w,h);
    lv_obj_set_style_bg_color(r,color(ink),0);lv_obj_set_style_bg_opa(r,LV_OPA_COVER,0);
    lv_obj_remove_flag(r,LV_OBJ_FLAG_CLICKABLE|LV_OBJ_FLAG_SCROLLABLE);
    return r;
}

static void reveal(void *obj,int32_t width){lv_obj_set_width(obj,width);}

static lv_obj_t *button(const char *value,int x,int y,int w,int h,int code,int parameter,bool selected){
    bool primary=code==NEXT || code==START || code==SAVE || code==RATE;
    lv_obj_t *b=lv_button_create(lv_screen_active());
    lv_obj_remove_style_all(b);
    lv_obj_set_pos(b,x,y);lv_obj_set_size(b,w,h);
    lv_obj_set_style_radius(b,0,0);
    lv_obj_set_style_border_width(b,1,0);
    lv_obj_set_style_border_color(b,color(selected?0xff8c32:0x48534e),0);
    lv_obj_set_style_bg_color(b,color(primary?0xff8c32:selected?0x241b13:0x101614),0);
    lv_obj_set_style_bg_opa(b,LV_OPA_COVER,0);
    lv_obj_set_style_bg_color(b,color(0x48534e),LV_STATE_PRESSED);
    lv_obj_set_style_border_color(b,color(0xe8eceb),LV_STATE_PRESSED);
    lv_obj_set_style_pad_all(b,6,0);
    if(selected && !primary){
        lv_obj_t *mark=lv_obj_create(b);lv_obj_remove_style_all(mark);
        lv_obj_set_size(mark,3,h-14);lv_obj_set_pos(mark,0,0);
        lv_obj_set_style_bg_color(mark,color(0xff8c32),0);lv_obj_set_style_bg_opa(mark,LV_OPA_COVER,0);
        lv_obj_remove_flag(mark,LV_OBJ_FLAG_CLICKABLE);
    }
    lv_obj_t *l=lv_label_create(b);lv_label_set_text(l,value);lv_label_set_long_mode(l,LV_LABEL_LONG_DOT);
    lv_obj_set_style_text_font(l,&font_mono_18,0);
    lv_obj_set_width(l,w-18);lv_obj_set_style_text_align(l,LV_TEXT_ALIGN_CENTER,0);
    lv_obj_set_style_text_color(l,color(primary?0x080b0b:selected?0xff8c32:0xe8eceb),0);lv_obj_center(l);
    lv_obj_add_event_cb(b,action,LV_EVENT_CLICKED,(void *)(intptr_t)(code|(parameter<<8)));
    return b;
}

static void header(const char *title,bool back){
    if(back)button("<",8,4,44,36,BACK,0,false);
    text(title,back?62:16,10,page==CONFIG?174:240,28,0xe8eceb);
    rule(12,44,296,1,0x48534e);
    lv_obj_t *scan=rule(12,44,1,2,0xff8c32);
    lv_anim_t a;lv_anim_init(&a);lv_anim_set_var(&a,scan);lv_anim_set_exec_cb(&a,reveal);
    lv_anim_set_values(&a,1,296);lv_anim_set_duration(&a,200);lv_anim_start(&a);
}
static void footer(const char *title,int code){button(title,12,428,296,44,code,0,true);}
static void show_choice(int kind,int dim){choice_kind=kind;choice_dimension=dim;return_page=page;page=CHOICE;list_page=0;render();}
static void get_observations(void){cJSON *q=object();field(q,"brew_id",str(brew,"id"));field(q,"user_id",evaluator_id);awaiting_observations=true;request(q,"observations");}

static void weight_text(char *buffer,size_t size){
    char w[24]="—",c[24]="—";
    if(last_water>=0)snprintf(w,sizeof(w),"%.1f",last_water);
    if(last_coffee>=0)snprintf(c,sizeof(c),"%.1f",last_coffee);
    snprintf(buffer,size,"注水 %sg   杯中 %sg",w,c);
}

static void line(lv_layer_t *layer,float x1,float y1,float x2,float y2,uint32_t ink,int width){
    lv_draw_line_dsc_t d;lv_draw_line_dsc_init(&d);d.color=color(ink);d.width=width;
    d.p1.x=x1;d.p1.y=y1;d.p2.x=x2;d.p2.y=y2;lv_draw_line(layer,&d);
}

static void plot_draw(lv_event_t *event){
    lv_layer_t *layer=lv_event_get_layer(event);lv_area_t a;lv_obj_get_coords(lv_event_get_target(event),&a);
    int w=lv_area_get_width(&a),h=lv_area_get_height(&a);
    for(int i=0;i<6;i++){
        int x=a.x1+20+(w-30)*i/5,y=a.y1+10+(h-25)*i/5;
        line(layer,x,a.y1+10,x,a.y2-15,0x26312c,1);line(layer,a.x1+20,y,a.x2-10,y,0x26312c,1);
    }
    if(point_count<2)return;
    float max_t=fmaxf(1,ts[point_count-1]),max_y=10;
    for(int i=0;i<point_count;i++){max_y=fmaxf(max_y,ws[i]);max_y=fmaxf(max_y,cs[i]);}
    for(int series=0;series<2;series++)for(int i=1;i<point_count;i++){
        float y0=series?cs[i-1]:ws[i-1],y1=series?cs[i]:ws[i];if(y0<0 || y1<0)continue;
        line(layer,a.x1+20+ts[i-1]/max_t*(w-30),a.y2-15-y0/max_y*(h-25),a.x1+20+ts[i]/max_t*(w-30),a.y2-15-y1/max_y*(h-25),series?0xe8eceb:0xff8c32,2);
    }
}

static void radar_draw(lv_event_t *event){
    lv_layer_t *layer=lv_event_get_layer(event);lv_area_t a;lv_obj_get_coords(lv_event_get_target(event),&a);
    float cx=(a.x1+a.x2)/2.f,cy=(a.y1+a.y2)/2.f,r=54;
    const int dx[4]={0,1,0,-1},dy[4]={-1,0,1,0};
    for(int j=1;j<=4;j++)for(int i=0;i<4;i++)line(layer,cx+dx[i]*r*j/4,cy+dy[i]*r*j/4,cx+dx[(i+1)%4]*r*j/4,cy+dy[(i+1)%4]*r*j/4,0x34413c,1);
    for(int i=0;i<4;i++)line(layer,cx,cy,cx+dx[i]*r,cy+dy[i]*r,0x34413c,1);
    cJSON *prediction=cJSON_GetObjectItem(settings,"prediction");
    for(int i=0;i<4;i++){
        cJSON *v=cJSON_GetArrayItem(prediction,i),*next=cJSON_GetArrayItem(prediction,(i+1)%4);
        if(!cJSON_IsNumber(v))continue;
        float x=cx+dx[i]*r*v->valuedouble/4,y=cy+dy[i]*r*v->valuedouble/4;
        line(layer,x-2,y,x+2,y,0xff8c32,3);
        if(cJSON_IsNumber(next))line(layer,x,y,cx+dx[(i+1)%4]*r*next->valuedouble/4,cy+dy[(i+1)%4]*r*next->valuedouble/4,0xff8c32,2);
    }
}

static int step_candidate(int dim,int direction){
    cJSON *options=cJSON_GetObjectItem(settings,"candidates"),*current=cJSON_GetArrayItem(options,candidate);
    const char *keys[]={"grind","ratio","temp"};int best=candidate;double distance=1e9;
    for(int i=0;i<cJSON_GetArraySize(options);i++){
        cJSON *item=cJSON_GetArrayItem(options,i);bool same=true;
        for(int j=0;j<3;j++)if(j!=dim && fabs(num(item,keys[j])-num(current,keys[j]))>1e-6)same=false;
        double delta=(num(item,keys[dim])-num(current,keys[dim]))*direction;
        if(same && delta>1e-6 && delta<distance){best=i;distance=delta;}
    }
    return best;
}

static void load_context(void){
    cJSON_Delete(settings);settings=NULL;candidate=0;render();
    cJSON *q=object();context(q);field(q,"taste",taste_name(taste));request(q,"context");
}

static void slider_changed(lv_event_t *event){
    int i=(int)(intptr_t)lv_event_get_user_data(event);lv_obj_t *slider=lv_event_get_target(event);
    if(protocol_busy()){lv_slider_set_value(slider,scores[i]>=0?scores[i]:i==4?30:20,LV_ANIM_OFF);return;}
    scores[i]=lv_slider_get_value(slider);saved=false;notice[0]=0;
    lv_obj_set_style_bg_opa(slider,LV_OPA_COVER,LV_PART_INDICATOR);
    if(score_labels[i]){char s[12];snprintf(s,sizeof(s),"%.1f",scores[i]/10.f);lv_label_set_text(score_labels[i],s);}
}

static void score_slider(int i,int y){
    char title[32];snprintf(title,sizeof(title),"%s %s",i==4?"满意":labels[i],i==4?"1-5":"0-4");
    text(title,12,y,150,25,0xe8eceb);
    char s[12];if(scores[i]<0)strcpy(s,"—");else snprintf(s,sizeof(s),"%.1f",scores[i]/10.f);
    bool with_direction=i<4 && !sensory_only();
    score_labels[i]=text(s,with_direction?126:212,y,54,25,0xff8c32);
    button("—",with_direction?174:274,y-3,34,30,SCORE,i,false);
    lv_obj_t *slider=lv_slider_create(lv_screen_active());lv_obj_set_pos(slider,22,y+40);lv_obj_set_size(slider,with_direction?176:276,6);
    lv_slider_set_range(slider,i==4?10:0,i==4?50:40);lv_slider_set_value(slider,scores[i]>=0?scores[i]:i==4?30:20,LV_ANIM_OFF);
    lv_obj_set_style_radius(slider,0,LV_PART_MAIN);lv_obj_set_style_bg_color(slider,color(0x34413c),LV_PART_MAIN);
    lv_obj_set_style_radius(slider,0,LV_PART_INDICATOR);lv_obj_set_style_bg_color(slider,color(0xff8c32),LV_PART_INDICATOR);
    lv_obj_set_style_bg_opa(slider,scores[i]<0?LV_OPA_TRANSP:LV_OPA_COVER,LV_PART_INDICATOR);
    lv_obj_set_style_radius(slider,0,LV_PART_KNOB);lv_obj_set_style_bg_color(slider,color(0xe8eceb),LV_PART_KNOB);lv_obj_set_style_pad_all(slider,9,LV_PART_KNOB);
    lv_obj_set_ext_click_area(slider,18);lv_obj_add_event_cb(slider,slider_changed,LV_EVENT_VALUE_CHANGED,(void *)(intptr_t)i);
    lv_obj_add_event_cb(slider,slider_changed,LV_EVENT_PRESSED,(void *)(intptr_t)i);
}

static void draw_feedback(void){
    header(str(brew,"number"),true);
    button(person_name(evaluator_id),12,54,184,40,EVALUATORS,0,false);button("评价",204,54,104,40,OBSERVATIONS,0,false);
    bool personal=!sensory_only();
    if(personal)text("调整",224,100,84,22,0x87918d);
    for(int i=0;i<4;i++){
        int y=114+i*56;
        score_slider(i,y);
        if(personal)button(direction_names[directions[i]],224,y+12,84,40,DIRECTION,i,false);
    }
    if(personal)score_slider(4,338);
    text(saved?"已保存":notice,12,400,296,20,0xff8c32);
    button("保存",12,428,296,44,SAVE,0,true);
}

static void render(void){
    plot=NULL;weights=NULL;activity=NULL;memset(score_labels,0,sizeof(score_labels));
    lv_obj_t *screen=lv_screen_active();lv_obj_clean(screen);
    lv_obj_set_style_bg_color(screen,color(0x080b0b),0);lv_obj_set_style_text_color(screen,color(0xe8eceb),0);lv_obj_set_style_text_font(screen,&font_cn,0);
    lv_obj_remove_flag(screen,LV_OBJ_FLAG_SCROLLABLE);rule(12,420,296,1,0x26312c);
    activity=rule(12,477,32,2,0xff8c32);lv_obj_add_flag(activity,LV_OBJ_FLAG_HIDDEN);
    if(!connected){rule(40,182,240,1,0x48534e);rule(40,263,240,1,0x48534e);lv_obj_t *label=text("电脑未连接",40,213,240,30,0xff8c32);lv_obj_set_style_text_align(label,LV_TEXT_ALIGN_CENTER,0);return;}
    if(page==USERS){
        header("用户",false);int count=cJSON_GetArraySize(array("users"));
        if(!count)text("暂无用户",100,220,200,30,0x87918d);
        for(int i=list_page*4;i<count && i<list_page*4+4;i++){cJSON *u=cJSON_GetArrayItem(array("users"),i);button(str(u,"name"),12,62+(i%4)*78,296,68,SELECT_USER,i,false);}
        if(count>4){button("<",12,428,88,44,PAGE_PREV,0,false);button(">",220,428,88,44,PAGE_NEXT,0,false);}
    }else if(page==CONFIG){
        header(person_name(user_id),true);button("记录",244,4,64,36,RECORDS,0,false);
        button("享用模式",12,54,144,42,SET_MODE,0,mode==0);button("鉴赏模式",164,54,144,42,SET_MODE,1,mode==1);
        text("豆子",12,104,64,22,0x87918d);button(bean_name(),12,130,296,40,BEANS,0,false);
        if(!mode){
            text("口味",12,178,64,22,0x87918d);button(taste_name(taste),12,202,296,40,TASTES,0,false);
            text("感官预测",12,246,108,22,0x87918d);
            lv_obj_t *radar=lv_obj_create(screen);lv_obj_remove_style_all(radar);lv_obj_set_pos(radar,28,246);lv_obj_set_size(radar,264,148);lv_obj_remove_flag(radar,LV_OBJ_FLAG_CLICKABLE);lv_obj_add_event_cb(radar,radar_draw,LV_EVENT_DRAW_MAIN,NULL);
            const int x[]={128,232,128,20},y[]={244,308,382,308};
            for(int i=0;i<4;i++){char s[30];cJSON *v=cJSON_GetArrayItem(cJSON_GetObjectItem(settings,"prediction"),i);if(cJSON_IsNumber(v))snprintf(s,sizeof(s),"%s %.1f",labels[i],v->valuedouble);else snprintf(s,sizeof(s),"%s —",labels[i]);text(s,x[i],y[i],88,22,0xe8eceb);}
            cJSON *adjustments=cJSON_GetObjectItem(settings,"adjustments");
            for(int i=0;i<4;i++){
                cJSON *v=cJSON_GetArrayItem(adjustments,i);
                if(cJSON_IsString(v)){
                    char label[32];
                    snprintf(label,sizeof(label),"%s%s",labels[i],strcmp(v->valuestring,"不变")==0?"保持":v->valuestring);
                    text(label,12+i*74,397,74,22,0x87918d);
                }
            }
        }else{
            const char *keys[]={"grind","ratio","temp"},*names[]={"研磨","粉水比","水温"};
            cJSON *current=cJSON_GetArrayItem(cJSON_GetObjectItem(settings,"candidates"),candidate);
            for(int i=0;i<3;i++){
                int y=180+i*70;text(names[i],12,y,120,22,0x87918d);char s[24];
                if(!current)strcpy(s,"—");else if(i==1)snprintf(s,sizeof(s),"1:%g",num(current,keys[i]));else snprintf(s,sizeof(s),"%g%s",num(current,keys[i]),i==2?"℃":"");
                lv_obj_t *value=text(s,68,y+26,184,40,0xe8eceb);lv_obj_set_style_text_font(value,&font_mono_34,0);lv_obj_set_style_text_align(value,LV_TEXT_ALIGN_CENTER,0);
                lv_obj_t *minus=button("-",12,y+24,48,40,PARAM,i*2,false),*plus=button("+",260,y+24,48,40,PARAM,i*2+1,false);
                if(step_candidate(i,-1)==candidate)lv_obj_add_state(minus,LV_STATE_DISABLED);
                if(step_candidate(i,1)==candidate)lv_obj_add_state(plus,LV_STATE_DISABLED);
            }
        }
        footer("下一步",NEXT);
    }else if(page==PREVIEW){
        header("配方",true);text(bean_name(),12,56,296,28,0x87918d);
        const char *keys[]={"dose","grind","water","temp"},*titles[]={"投豆","研磨","注水","水温"},*units[]={"g","","ml","℃"};
        rule(160,106,1,284,0x48534e);rule(12,248,296,1,0x48534e);
        for(int i=0;i<4;i++){
            char s[40];int x=20+(i%2)*160,y=118+(i/2)*144;text(titles[i],x,y,120,24,0x87918d);snprintf(s,sizeof(s),"%.0f",num(recipe,keys[i]));
            lv_obj_t *value=text(s,x,y+36,120,44,0xe8eceb);lv_obj_set_style_text_font(value,&font_mono_34,0);text(units[i],x,y+88,120,24,0xff8c32);
        }footer("冲煮",START);
    }else if(page==BREW){
        header(str(brew,"number"),false);text(str(brew,"status_text"),12,56,296,28,0xe8eceb);
        char w[80];weight_text(w,sizeof(w));weights=text(point_count?w:"",12,92,296,24,0x87918d);
        plot=lv_obj_create(screen);lv_obj_remove_style_all(plot);lv_obj_set_pos(plot,12,122);lv_obj_set_size(plot,296,260);lv_obj_add_event_cb(plot,plot_draw,LV_EVENT_DRAW_MAIN,NULL);text("s",290,378,20,22,0x87918d);
        if(strcmp(str(brew,"status"),"completed")==0){button("下一杯",12,428,96,44,NEW_CUP,0,false);button("评价",116,428,192,44,RATE,0,true);}
        else if(strcmp(str(brew,"status"),"error")==0 || strcmp(str(brew,"status"),"cancelled")==0 || strcmp(str(brew,"status"),"unknown")==0)footer("返回",NEW_CUP);else footer("取消",CANCEL);
    }else if(page==FEEDBACK)draw_feedback();
    else if(page==HISTORY){
        header("记录",true);int count=cJSON_GetArraySize(history);
        for(int i=list_page*3;i<count && i<list_page*3+3;i++){cJSON *b=cJSON_GetArrayItem(history,i);char s[200];snprintf(s,sizeof(s),"%s %s\n%s",str(b,"number"),str(b,"status_text"),str(b,"bean"));button(s,12,60+(i%3)*110,296,96,OPEN_RECORD,i,false);}
        button("<",12,428,88,44,PAGE_PREV,0,false);button(">",220,428,88,44,PAGE_NEXT,0,false);
    }else if(page==CHOICE){
        const char *title=choice_kind==CH_BEAN?"豆子":choice_kind==CH_TASTE?"口味":choice_kind==CH_EVALUATOR?"评价者":choice_kind==CH_DIRECTION?labels[choice_dimension]:"评价";header(title,true);
        int count=choice_kind==CH_BEAN?cJSON_GetArraySize(array("beans")):choice_kind==CH_TASTE?cJSON_GetArraySize(array("tastes")):choice_kind==CH_EVALUATOR?cJSON_GetArraySize(array("users")):choice_kind==CH_DIRECTION?4:1+cJSON_GetArraySize(observations);
        for(int i=list_page*8;i<count && i<list_page*8+8;i++){
            char buffer[48];const char *value="";
            if(choice_kind==CH_BEAN)value=str(cJSON_GetArrayItem(array("beans"),i),"name");
            if(choice_kind==CH_TASTE)value=taste_name(i);
            if(choice_kind==CH_EVALUATOR)value=str(cJSON_GetArrayItem(array("users"),i),"name");
            if(choice_kind==CH_DIRECTION)value=direction_names[i];
            if(choice_kind==CH_OBSERVATION){if(!i)value="新评价";else{snprintf(buffer,sizeof(buffer),"第%d次",count-i);value=buffer;}}
            button(value,12,54+(i%8)*43,296,39,CHOICE_ITEM,i,false);
        }
        if(count>8){button("<",12,428,88,44,PAGE_PREV,0,false);button(">",220,428,88,44,PAGE_NEXT,0,false);}
    }
    if(notice[0] && page!=FEEDBACK)text(notice,12,400,296,22,0xff8c32);
}

static void action(lv_event_t *event){
    if(protocol_busy())return;
    int value=(int)(intptr_t)lv_event_get_user_data(event),code=value&255,p=value>>8;
    cJSON *q=object();notice[0]=0;saved=false;
    if(code==SELECT_USER){strlcpy(user_id,str(cJSON_GetArrayItem(array("users"),p),"id"),sizeof(user_id));mode=0;taste=0;page=CONFIG;load_context();cJSON_Delete(q);return;}
    if(code==SET_MODE){mode=p;load_context();cJSON_Delete(q);return;}
    if(code==PARAM)candidate=step_candidate(p/2,p%2?1:-1);
    if(code==BEANS){cJSON_Delete(q);show_choice(CH_BEAN,0);return;}
    if(code==TASTES){cJSON_Delete(q);show_choice(CH_TASTE,0);return;}
    if(code==NEXT){
        context(q);
        if(mode){
            cJSON *current=cJSON_GetArrayItem(cJSON_GetObjectItem(settings,"candidates"),candidate);
            if(!current){cJSON_Delete(q);return;}
            cJSON *params=cJSON_AddObjectToObject(q,"parameters");const char *keys[]={"grind","ratio","temp"};
            for(int i=0;i<3;i++)cJSON_AddNumberToObject(params,keys[i],num(current,keys[i]));
            request(q,"configure");
        }else{field(q,"taste",taste_name(taste));request(q,"recommend");}return;
    }
    if(code==START){context(q);field(q,"recommendation_id",str(recipe,"id"));cJSON_AddBoolToObject(q,"confirmed",true);request(q,"confirm");return;}
    if(code==CANCEL){field(q,"brew_id",str(brew,"id"));request(q,"cancel");return;}
    if(code==NEW_CUP){page=USERS;list_page=0;}
    if(code==RECORDS){field(q,"user_id",user_id);request(q,"history");return;}
    if(code==OPEN_RECORD){replace(&brew,cJSON_GetArrayItem(history,p));point_count=0;since=0;last_point=-1;last_water=last_coffee=-1;page=BREW;}
    if(code==RATE){strlcpy(evaluator_id,user_id,sizeof(evaluator_id));new_observation();page=FEEDBACK;cJSON_Delete(q);get_observations();return;}
    if(code==EVALUATORS){cJSON_Delete(q);show_choice(CH_EVALUATOR,0);return;}
    if(code==OBSERVATIONS){cJSON_Delete(q);show_choice(CH_OBSERVATION,0);return;}
    if(code==SCORE)scores[p]=-1;
    if(code==LIKE)scores[4]=scores[4]==p?-1:p;
    if(code==DIRECTION){cJSON_Delete(q);show_choice(CH_DIRECTION,p);return;}
    if(code==CHOICE_ITEM){
        if(choice_kind==CH_BEAN)strlcpy(bean_id,str(cJSON_GetArrayItem(array("beans"),p),"id"),sizeof(bean_id));
        if(choice_kind==CH_TASTE)taste=p;
        if(choice_kind==CH_EVALUATOR){strlcpy(evaluator_id,str(cJSON_GetArrayItem(array("users"),p),"id"),sizeof(evaluator_id));page=FEEDBACK;cJSON_Delete(q);get_observations();return;}
        if(choice_kind==CH_DIRECTION)directions[choice_dimension]=p;
        if(choice_kind==CH_OBSERVATION){
            if(!p)new_observation();
            else {
                cJSON *r=cJSON_GetArrayItem(observations,p-1);strlcpy(observation_id,str(r,"id"),sizeof(observation_id));
                for(int i=0;i<5;i++){cJSON *v=cJSON_GetArrayItem(cJSON_GetObjectItem(r,"scores"),i);scores[i]=cJSON_IsNumber(v)?lround(v->valuedouble*10):-1;}
                for(int i=0;i<4;i++){directions[i]=0;const char *v=str(cJSON_GetObjectItem(r,"directions"),labels[i]);for(int j=1;j<4;j++)if(strcmp(v,direction_values[j])==0)directions[i]=j;}
            }
        }
        page=return_page;
        if(choice_kind==CH_BEAN || choice_kind==CH_TASTE){load_context();cJSON_Delete(q);return;}
    }
    if(code==SAVE){
        bool valid=false;cJSON *values=cJSON_AddArrayToObject(q,"scores");
        for(int i=0;i<5;i++){if(scores[i]<0 || (i==4 && sensory_only()))cJSON_AddItemToArray(values,cJSON_CreateNull());else{cJSON_AddItemToArray(values,cJSON_CreateNumber(scores[i]/10.0));valid=true;}}
        cJSON *d=cJSON_AddObjectToObject(q,"directions");for(int i=0;i<4;i++)if(directions[i] && !sensory_only()){field(d,labels[i],direction_values[directions[i]]);valid=true;}
        if(valid){field(q,"brew_id",str(brew,"id"));field(q,"user_id",evaluator_id);field(q,"observation_id",observation_id);request(q,"feedback");return;}
    }
    if(code==BACK){page=page==CONFIG?USERS:page==CHOICE?return_page:page==PREVIEW?CONFIG:page==FEEDBACK?BREW:CONFIG;list_page=0;}
    if(code==PAGE_PREV && list_page>0)list_page--;
    if(code==PAGE_NEXT){int n=page==USERS?cJSON_GetArraySize(array("users")):page==HISTORY?cJSON_GetArraySize(history):choice_kind==CH_BEAN?cJSON_GetArraySize(array("beans")):choice_kind==CH_TASTE?cJSON_GetArraySize(array("tastes")):choice_kind==CH_EVALUATOR?cJSON_GetArraySize(array("users")):choice_kind==CH_OBSERVATION?1+cJSON_GetArraySize(observations):4;int size=page==USERS?4:page==HISTORY?3:8;if((list_page+1)*size<n)list_page++;}
    cJSON_Delete(q);render();
}

void ui_response(cJSON *q){
    bool initial=!connected;connected=true;last_response=esp_timer_get_time();
    if(!cJSON_IsTrue(cJSON_GetObjectItem(q,"ok"))){strlcpy(notice,str(q,"error"),sizeof(notice));render();return;}
    const char *op=protocol_operation();cJSON *d=cJSON_GetObjectItem(q,"data");
    if(strcmp(op,"hello")==0){
        bool changed=!catalog || !cJSON_Compare(cJSON_GetObjectItem(catalog,"users"),cJSON_GetObjectItem(d,"users"),true) || !cJSON_Compare(cJSON_GetObjectItem(catalog,"beans"),cJSON_GetObjectItem(d,"beans"),true);
        replace(&catalog,d);
        if(!bean_id[0] && cJSON_GetArraySize(array("beans")))strlcpy(bean_id,str(cJSON_GetArrayItem(array("beans"),0),"id"),sizeof(bean_id));
        if(initial){
            cJSON *active=cJSON_GetObjectItem(d,"active");if(cJSON_IsObject(active)){replace(&brew,active);strlcpy(user_id,str(brew,"user_id"),sizeof(user_id));page=BREW;}
        }
        if(changed){
            if((user_id[0] && !person_exists(user_id)) || (evaluator_id[0] && !person_exists(evaluator_id))){user_id[0]=evaluator_id[0]=0;page=USERS;list_page=0;}
            if(brew && !person_exists(str(brew,"user_id"))){cJSON_DeleteItemFromObject(brew,"sensory_only");cJSON_AddBoolToObject(brew,"sensory_only",true);}
        }
        if(initial || (changed && page==USERS))render();
        return;
    }
    if(strcmp(op,"context")==0){replace(&settings,d);candidate=(int)num(d,"selected");}
    if(strcmp(op,"recommend")==0 || strcmp(op,"configure")==0){replace(&recipe,d);page=PREVIEW;}
    if(strcmp(op,"confirm")==0){replace(&brew,d);page=BREW;point_count=0;since=0;last_point=-1;last_water=last_coffee=-1;}
    if(strcmp(op,"state")==0){
        bool changed=strcmp(str(brew,"status"),str(d,"status"))!=0;
        cJSON *sample=NULL;cJSON_ArrayForEach(sample,cJSON_GetObjectItem(d,"samples")){
            since=(int)num(sample,"id");float t=num(sample,"elapsed");cJSON *w=cJSON_GetObjectItem(sample,"water_g"),*c=cJSON_GetObjectItem(sample,"coffee_g");
            if(cJSON_IsNumber(w))last_water=w->valuedouble;
            if(cJSON_IsNumber(c))last_coffee=c->valuedouble;
            if(t-last_point>=.5f){if(point_count==480){memmove(ts,ts+1,479*sizeof(float));memmove(ws,ws+1,479*sizeof(float));memmove(cs,cs+1,479*sizeof(float));point_count--;}
                ts[point_count]=t;ws[point_count]=last_water;cs[point_count]=last_coffee;point_count++;last_point=t;}
        }
        replace(&brew,d);
        if(page==BREW && !changed){if(plot)lv_obj_invalidate(plot);if(weights){char s[80];weight_text(s,sizeof(s));lv_label_set_text(weights,point_count?s:"");}return;}
    }
    if(strcmp(op,"history")==0){replace(&history,d);page=HISTORY;list_page=0;}
    if(strcmp(op,"observations")==0){replace(&observations,d);if(awaiting_observations){new_observation();awaiting_observations=false;}page=FEEDBACK;}
    if(strcmp(op,"feedback")==0){
        saved=true;render();
        cJSON *next=object();field(next,"brew_id",str(brew,"id"));field(next,"user_id",evaluator_id);request(next,"observations");return;
    }
    render();
}

void ui_poll(void){
    int64_t now=esp_timer_get_time();
    if(protocol_busy()){
        if(!busy_since)busy_since=now;
        if(activity && now-busy_since>350000){
            lv_obj_remove_flag(activity,LV_OBJ_FLAG_HIDDEN);
            lv_obj_set_x(activity,12+(int)((now/80000)%14)*18);
        }
    }else{busy_since=0;if(activity)lv_obj_add_flag(activity,LV_OBJ_FLAG_HIDDEN);}
    if(connected && now-last_response>4000000){connected=false;render();}
    if(protocol_busy())return;
    if(!connected || now-last_poll>2000000){request(object(),"hello");return;}
    if(page==BREW && brew && now-last_poll>500000){cJSON *q=object();field(q,"brew_id",str(brew,"id"));cJSON_AddNumberToObject(q,"since",since);request(q,"state");}
}

void ui_init(void){new_observation();render();ui_boot_logo();last_poll=0;}
