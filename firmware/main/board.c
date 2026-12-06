#include <stdlib.h>
#include <string.h>
#include <math.h>
#include <stdio.h>
#include "terminal.h"
#include "freertos/FreeRTOS.h"
#include "freertos/task.h"
#include "driver/gpio.h"
#include "driver/spi_master.h"
#include "driver/i2c.h"
#include "esp_lcd_panel_io.h"
#include "esp_lcd_panel_ops.h"
#include "esp_lcd_st7796.h"
#include "esp_timer.h"
#include "esp_system.h"
#include "esp_rom_uart.h"
#include "nvs_flash.h"
#include "nvs.h"

static esp_lcd_panel_handle_t panel;
static spi_device_handle_t touch_spi;
static int gt_address;
static float affine[6];
static lv_display_t *display;

static uint16_t xpt(uint8_t command) {
    uint8_t tx[3]={command,0,0},rx[3]={0};
    spi_transaction_t t={.length=24,.tx_buffer=tx,.rx_buffer=rx};
    if(spi_device_transmit(touch_spi,&t)!=ESP_OK)return 0;
    return ((rx[1]<<8)|rx[2])>>3;
}

static esp_err_t gt_read(uint16_t reg,uint8_t *data,size_t n) {
    uint8_t r[2]={reg>>8,reg&255};
    return i2c_master_write_read_device(I2C_NUM_0,gt_address,r,2,data,n,pdMS_TO_TICKS(20));
}

static bool raw_touch(int *x,int *y) {
    if(gt_address) {
        uint8_t status=0,data[4];
        if(gt_read(0x814e,&status,1)!=ESP_OK || !(status&0x80))return false;
        bool pressed=(status&15)>0 && gt_read(0x8150,data,4)==ESP_OK;
        uint8_t clear[3]={0x81,0x4e,0};
        i2c_master_write_to_device(I2C_NUM_0,gt_address,clear,3,pdMS_TO_TICKS(20));
        if(pressed){*x=data[0]|(data[1]<<8);*y=data[2]|(data[3]<<8);}
        return pressed;
    }
    if(!touch_spi || gpio_get_level(36))return false;
    int pressure=xpt(0xb0)+4095-xpt(0xc0);
    if(pressure<600)return false;
    int sx=0,sy=0;
    for(int i=0;i<4;i++){sx+=xpt(0xd0);sy+=xpt(0x90);}
    *x=sx/4;*y=sy/4;
    return !gpio_get_level(36) && *x>0 && *x<4095 && *y>0 && *y<4095;
}

static void touch_read(lv_indev_t *indev,lv_indev_data_t *data) {
    int x,y;
    if(raw_touch(&x,&y)) {
        int px=lroundf(affine[0]*x+affine[1]*y+affine[2]);
        int py=lroundf(affine[3]*x+affine[4]*y+affine[5]);
        data->point=portrait_touch(px,py);
        data->state=LV_INDEV_STATE_PRESSED;
    } else data->state=LV_INDEV_STATE_RELEASED;
}

static bool flush_done(esp_lcd_panel_io_handle_t io,esp_lcd_panel_io_event_data_t *event,void *ctx) {
    lv_display_flush_ready(ctx);
    return false;
}

static void flush(lv_display_t *disp,const lv_area_t *a,uint8_t *pixels) {
    lv_draw_sw_rgb565_swap(pixels,(a->x2-a->x1+1)*(a->y2-a->y1+1));
    esp_lcd_panel_draw_bitmap(panel,a->x1,a->y1,a->x2+1,a->y2+1,pixels);
}

static void tick(void *arg) {lv_tick_inc(2);}

static void calibrate(void) {
    nvs_handle_t nvs;
    ESP_ERROR_CHECK(nvs_open("touch",NVS_READWRITE,&nvs));
    size_t size=sizeof(affine);
    if(nvs_get_blob(nvs,"affine",affine,&size)==ESP_OK && size==sizeof(affine)){nvs_close(nvs);return;}
    const int tx[3]={35,285,160},ty[3]={35,35,445};
    float m[3][5];
    for(int i=0;i<3;i++) {
        lv_obj_clean(lv_screen_active());
        lv_obj_set_style_bg_color(lv_screen_active(),lv_color_hex(0x111819),0);
        lv_obj_t *label=lv_label_create(lv_screen_active());
        lv_obj_set_style_text_font(label,&font_cn,0);
        lv_obj_set_style_text_color(label,lv_color_hex(0xedf1e9),0);
        lv_label_set_text(label,"触摸校准");
        lv_obj_align(label,LV_ALIGN_CENTER,0,-35);
        lv_obj_t *cross=lv_label_create(lv_screen_active());
        lv_label_set_text(cross,"+");
        lv_obj_set_style_text_color(cross,lv_color_hex(0xc7db9b),0);
        lv_obj_set_style_text_font(cross,&lv_font_montserrat_16,0);
        lv_obj_set_pos(cross,tx[i]-6,ty[i]-8);
        int x=0,y=0;
        int released=0,stable=0,sx=0,sy=0;
        bool armed=false;
        while(1) {
            bool pressed=raw_touch(&x,&y);
            if(!pressed){if(++released>=10)armed=true;stable=0;sx=0;sy=0;}
            else if(armed){
                sx+=x;sy+=y;
                if(++stable>=5){
                    x=sx/stable;y=sy/stable;
                    bool distinct=true;
                    for(int j=0;j<i;j++){
                        float dx=x-m[j][0],dy=y-m[j][1],minimum=gt_address?30:200;
                        if(dx*dx+dy*dy<minimum*minimum)distinct=false;
                    }
                    if(distinct)break;
                    armed=false;released=0;stable=0;sx=0;sy=0;
                }
            }else released=0;
            lv_timer_handler();
            vTaskDelay(pdMS_TO_TICKS(10));
        }
        m[i][0]=x;m[i][1]=y;m[i][2]=1;m[i][3]=479-ty[i];m[i][4]=tx[i];
        vTaskDelay(pdMS_TO_TICKS(180));
    }
    for(int j=0;j<3;j++) {
        int p=j;
        for(int i=j+1;i<3;i++)if(fabsf(m[i][j])>fabsf(m[p][j]))p=i;
        for(int k=0;k<5;k++){float v=m[j][k];m[j][k]=m[p][k];m[p][k]=v;}
        if(fabsf(m[j][j])<.00001f){nvs_close(nvs);esp_restart();}
        float d=m[j][j];
        for(int k=0;k<5;k++)m[j][k]/=d;
        for(int i=0;i<3;i++)if(i!=j){float f=m[i][j];for(int k=0;k<5;k++)m[i][k]-=f*m[j][k];}
    }
    for(int j=0;j<3;j++){affine[j]=m[j][3];affine[j+3]=m[j][4];}
    nvs_set_blob(nvs,"affine",affine,sizeof(affine));nvs_commit(nvs);nvs_close(nvs);
    lv_obj_clean(lv_screen_active());
}

void board_init(void) {
    gpio_config_t backlight={.pin_bit_mask=1ULL<<27,.mode=GPIO_MODE_OUTPUT};
    ESP_ERROR_CHECK(gpio_config(&backlight));
    gpio_set_level(27,0);
    spi_bus_config_t bus={.mosi_io_num=13,.miso_io_num=12,.sclk_io_num=14,.quadwp_io_num=-1,.quadhd_io_num=-1,.max_transfer_sz=320*24*2};
    ESP_ERROR_CHECK(spi_bus_initialize(SPI2_HOST,&bus,SPI_DMA_CH_AUTO));
    esp_lcd_panel_io_handle_t io;
    esp_lcd_panel_io_spi_config_t cfg={.dc_gpio_num=2,.cs_gpio_num=15,.pclk_hz=24000000,.lcd_cmd_bits=8,.lcd_param_bits=8,.spi_mode=0,.trans_queue_depth=4};
    ESP_ERROR_CHECK(esp_lcd_new_panel_io_spi((esp_lcd_spi_bus_handle_t)SPI2_HOST,&cfg,&io));
    esp_lcd_panel_dev_config_t pcfg={.reset_gpio_num=-1,.rgb_ele_order=LCD_RGB_ELEMENT_ORDER_BGR,.bits_per_pixel=16};
    ESP_ERROR_CHECK(esp_lcd_new_panel_st7796(io,&pcfg,&panel));
    ESP_ERROR_CHECK(esp_lcd_panel_reset(panel));
    ESP_ERROR_CHECK(esp_lcd_panel_init(panel));
    ESP_ERROR_CHECK(esp_lcd_panel_swap_xy(panel,false));
    ESP_ERROR_CHECK(esp_lcd_panel_mirror(panel,true,false));
    ESP_ERROR_CHECK(esp_lcd_panel_disp_on_off(panel,true));
    lv_init();
    display=lv_display_create(320,480);
    void *b1=spi_bus_dma_memory_alloc(SPI2_HOST,320*24*2,0);
    void *b2=spi_bus_dma_memory_alloc(SPI2_HOST,320*24*2,0);
    assert(b1 && b2);
    lv_display_set_buffers(display,b1,b2,320*24*2,LV_DISPLAY_RENDER_MODE_PARTIAL);
    lv_display_set_color_format(display,LV_COLOR_FORMAT_RGB565);
    lv_display_set_flush_cb(display,flush);
    esp_lcd_panel_io_callbacks_t callbacks={.on_color_trans_done=flush_done};
    ESP_ERROR_CHECK(esp_lcd_panel_io_register_event_callbacks(io,&callbacks,display));
    esp_timer_handle_t timer;
    esp_timer_create_args_t timer_cfg={.callback=tick,.name="lvgl"};
    ESP_ERROR_CHECK(esp_timer_create(&timer_cfg,&timer));
    ESP_ERROR_CHECK(esp_timer_start_periodic(timer,2000));
    gpio_set_level(27,1);
    gpio_set_direction(25,GPIO_MODE_OUTPUT);
    gpio_set_direction(21,GPIO_MODE_OUTPUT);
    gpio_set_level(25,0);gpio_set_level(21,0);
    vTaskDelay(pdMS_TO_TICKS(10));
    gpio_set_level(25,1);
    vTaskDelay(pdMS_TO_TICKS(60));
    gpio_set_direction(21,GPIO_MODE_INPUT);
    i2c_config_t icfg={.mode=I2C_MODE_MASTER,.sda_io_num=33,.scl_io_num=32,.sda_pullup_en=GPIO_PULLUP_ENABLE,.scl_pullup_en=GPIO_PULLUP_ENABLE,.master.clk_speed=100000};
    ESP_ERROR_CHECK(i2c_param_config(I2C_NUM_0,&icfg));
    ESP_ERROR_CHECK(i2c_driver_install(I2C_NUM_0,I2C_MODE_MASTER,0,0,0));
    for(int i=0;i<2;i++) {
        gt_address=i?0x14:0x5d;
        uint8_t product[4]={0};
        if(gt_read(0x8140,product,4)==ESP_OK && product[0]=='9')break;
        gt_address=0;
    }
    if(!gt_address) {
        i2c_driver_delete(I2C_NUM_0);
        spi_device_interface_config_t tc={.clock_speed_hz=2000000,.mode=0,.spics_io_num=33,.queue_size=1};
        ESP_ERROR_CHECK(spi_bus_add_device(SPI2_HOST,&tc,&touch_spi));
        gpio_set_direction(36,GPIO_MODE_INPUT);
    }
    printf("{\"v\":1,\"event\":\"touch\",\"driver\":\"%s\"}\n",gt_address?"GT911":"XPT2046");
    fflush(stdout);
    esp_rom_output_tx_wait_idle(0);
    calibrate();
    lv_indev_t *input=lv_indev_create();
    lv_indev_set_type(input,LV_INDEV_TYPE_POINTER);
    lv_indev_set_read_cb(input,touch_read);
}
