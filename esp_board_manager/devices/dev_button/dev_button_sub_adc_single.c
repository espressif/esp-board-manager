/*
 * SPDX-FileCopyrightText: 2025 Espressif Systems (Shanghai) CO., LTD
 * SPDX-License-Identifier: LicenseRef-Espressif-Modified-MIT
 *
 * See LICENSE file for details.
 */

#include <string.h>
#include "esp_log.h"
#include "esp_board_periph.h"
#include "esp_board_device.h"
#include "esp_board_manager_defs.h"
#include "esp_board_entry.h"
#include "dev_button.h"
#include "periph_adc.h"
#include "button_adc.h"

static const char *TAG = "DEV_BUTTON_SUB_ADC_SINGLE";
static uint8_t s_adc_single_rollback_failed_handle;

int dev_button_sub_adc_single_init(void *cfg, int cfg_size, void **device_handle)
{
    // Get ADC handle from board manager periph
    const dev_button_config_t *config = (const dev_button_config_t *)cfg;
    periph_adc_handle_t *adc_periph_handle = NULL;
    esp_err_t ret = esp_board_periph_ref_handle(config->sub_cfg.adc.adc_name, (void **)&adc_periph_handle);
    if (ret != ESP_OK || adc_periph_handle == NULL) {
        ESP_LOGE(TAG, "Failed to get ADC handle for %s: %s",
                 config->sub_cfg.adc.adc_name, esp_err_to_name(ret));
        return -1;
    }

    // Get ADC configuration to get unit_id and channel_id
    periph_adc_config_t *adc_cfg = NULL;
    ret = esp_board_periph_get_config(config->sub_cfg.adc.adc_name, (void **)&adc_cfg);
    if (ret != ESP_OK) {
        ESP_LOGE(TAG, "Failed to get ADC config for %s: %s", config->sub_cfg.adc.adc_name, esp_err_to_name(ret));
        goto cleanup;
    }

    // Check if ADC is in oneshot mode
    if (adc_cfg->role != ESP_BOARD_PERIPH_ROLE_ONESHOT) {
        ESP_LOGE(TAG, "Unsupported ADC role for ADC button: %d", adc_cfg->role);
        goto cleanup;
    }

    // Create adc button(s)
    dev_button_handles_t *button_handles = calloc(1, sizeof(dev_button_handles_t));
    if (button_handles == NULL) {
        ESP_LOGE(TAG, "Failed to allocate memory for dev_button_sub_adc_single");
        goto cleanup;
    }

    // Initialize single ADC button
    ESP_LOGI(TAG, "Initializing single ADC button on unit %d, channel %d, button index: %d",
             adc_cfg->cfg.oneshot.unit_cfg.unit_id,
             adc_cfg->cfg.oneshot.channel_id,
             config->sub_cfg.adc.single.button_index);

    // Prepare ADC button configuration
    button_adc_config_t adc_button_cfg = {
        .adc_handle = &adc_periph_handle->oneshot,
        .unit_id = adc_cfg->cfg.oneshot.unit_cfg.unit_id,
        .adc_channel = adc_cfg->cfg.oneshot.channel_id,
        .button_index = config->sub_cfg.adc.single.button_index,
        .min = config->sub_cfg.adc.single.min_voltage,
        .max = config->sub_cfg.adc.single.max_voltage,
    };

    ret = iot_button_new_adc_device(&config->button_timing_cfg, &adc_button_cfg, &button_handles->button_handles[0]);
    if (ret != ESP_OK) {
        ESP_LOGE(TAG, "Failed to create ADC button: %s", esp_err_to_name(ret));
        free(button_handles);
        goto cleanup;
    }

    // Store handle into pre-allocated structure
    button_handles->num_buttons = 1;
    *device_handle = button_handles;
    return 0;

cleanup:
    if (esp_board_periph_unref_handle(config->sub_cfg.adc.adc_name) != ESP_OK) {
        *device_handle = &s_adc_single_rollback_failed_handle;
    }
    return -1;
}

int dev_button_sub_adc_single_deinit(void *device_handle)
{
    if (device_handle == NULL) {
        ESP_LOGE(TAG, "Invalid parameters");
        return -1;
    }

    // Deinitialize all buttons
    dev_button_handles_t *button_handles = (dev_button_handles_t *)device_handle;
    esp_err_t ret = ESP_OK;
    esp_err_t err;
    for (size_t i = 0; i < button_handles->num_buttons; i++) {
        if (button_handles->button_handles[i]) {
            err = iot_button_delete(button_handles->button_handles[i]);
            ret = ret != ESP_OK ? ret : err;
            button_handles->button_handles[i] = NULL;
        }
    }

    // Unreference ADC peripheral handle
    dev_button_config_t *cfg = NULL;
    err = esp_board_device_get_config_by_handle(device_handle, (void **)&cfg);
    if (err != ESP_OK) {
        ESP_LOGE(TAG, "Failed to get button config: %s", esp_err_to_name(err));
        ret = ret != ESP_OK ? ret : err;
    }
    if (cfg && cfg->sub_cfg.adc.adc_name) {
        err = esp_board_periph_unref_handle(cfg->sub_cfg.adc.adc_name);
        ret = ret != ESP_OK ? ret : err;
    }
    free(device_handle);
    if (ret == ESP_OK) {
        ESP_LOGI(TAG, "Successfully deinitialized ADC single button");
    }
    return ret;
}

ESP_BOARD_SUBTYPE_ENTRY_IMPLEMENT(button, adc_single, dev_button_sub_adc_single_init, dev_button_sub_adc_single_deinit);
