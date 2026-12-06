#include <stdio.h>
#include <string.h>
#include <stdlib.h>
#include "terminal.h"
#include "esp_random.h"
#include "esp_timer.h"
#include "esp_system.h"
#include "nvs_flash.h"
#include "freertos/FreeRTOS.h"
#include "freertos/queue.h"
#include "freertos/task.h"
#include "driver/uart.h"

static QueueHandle_t received;
static char *pending;
static char pending_id[64],operation[24];
static uint32_t boot_id[2],sequence;
static int64_t sent_at;

bool protocol_busy(void){return pending!=NULL;}
const char *protocol_operation(void){return operation;}

void protocol_send(cJSON *q,const char *op) {
    if(pending){cJSON_Delete(q);return;}
    snprintf(pending_id,sizeof(pending_id),"%08lx%08lx:%lu",(unsigned long)boot_id[0],(unsigned long)boot_id[1],(unsigned long)++sequence);
    cJSON_AddNumberToObject(q,"v",1);
    cJSON_AddStringToObject(q,"id",pending_id);
    cJSON_AddStringToObject(q,"op",op);
    strlcpy(operation,op,sizeof(operation));
    pending=cJSON_PrintUnformatted(q);
    cJSON_Delete(q);
    if(pending){uart_write_bytes(UART_NUM_0,pending,strlen(pending));uart_write_bytes(UART_NUM_0,"\n",1);sent_at=esp_timer_get_time();}
}

static void rx_task(void *arg) {
    char *line=malloc(32768);
    int length=0;
    uint8_t bytes[256];
    while(1) {
        int n=uart_read_bytes(UART_NUM_0,bytes,sizeof(bytes),pdMS_TO_TICKS(50));
        for(int i=0;i<n;i++) {
            if(bytes[i]=='\n') {
                line[length]=0;
                cJSON *q=cJSON_Parse(line);
                length=0;
                if(q && xQueueSend(received,&q,0)!=pdTRUE)cJSON_Delete(q);
            } else if(length<32767)line[length++]=bytes[i];
            else length=0;
        }
    }
}

void app_main(void) {
    esp_err_t err=nvs_flash_init();
    if(err==ESP_ERR_NVS_NO_FREE_PAGES || err==ESP_ERR_NVS_NEW_VERSION_FOUND){ESP_ERROR_CHECK(nvs_flash_erase());ESP_ERROR_CHECK(nvs_flash_init());}
    else ESP_ERROR_CHECK(err);
    esp_fill_random(boot_id,sizeof(boot_id));
    board_init();
    uart_config_t cfg={.baud_rate=115200,.data_bits=UART_DATA_8_BITS,.parity=UART_PARITY_DISABLE,.stop_bits=UART_STOP_BITS_1,.flow_ctrl=UART_HW_FLOWCTRL_DISABLE,.source_clk=UART_SCLK_DEFAULT};
    ESP_ERROR_CHECK(uart_driver_install(UART_NUM_0,32768,0,0,NULL,0));
    ESP_ERROR_CHECK(uart_param_config(UART_NUM_0,&cfg));
    received=xQueueCreate(4,sizeof(cJSON *));
    xTaskCreate(rx_task,"serial",6144,NULL,3,NULL);
    ui_init();
    while(1) {
        cJSON *q;
        while(xQueueReceive(received,&q,0)==pdTRUE) {
            cJSON *id=cJSON_GetObjectItem(q,"id");
            if(pending && cJSON_IsString(id) && strcmp(id->valuestring,pending_id)==0) {
                free(pending);pending=NULL;
                ui_response(q);
            }
            cJSON_Delete(q);
        }
        if(pending && esp_timer_get_time()-sent_at>1500000){uart_write_bytes(UART_NUM_0,pending,strlen(pending));uart_write_bytes(UART_NUM_0,"\n",1);sent_at=esp_timer_get_time();}
        ui_poll();
        uint32_t delay=lv_timer_handler();
        vTaskDelay(pdMS_TO_TICKS(LV_CLAMP(5,delay,20)));
    }
}
