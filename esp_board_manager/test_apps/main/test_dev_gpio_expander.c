/*
 * SPDX-FileCopyrightText: 2025-2026 Espressif Systems (Shanghai) CO., LTD
 * SPDX-License-Identifier: LicenseRef-Espressif-Modified-MIT
 *
 * See LICENSE file for details.
 */

#include "esp_check.h"
#include "esp_log.h"
#include "dev_gpio_expander.h"
#include "esp_board_manager.h"
#include "esp_io_expander.h"
#include "bmgr_test_names.h"
#include "test_dev_gpio_expander.h"

static const char *TAG = "TEST_GPIO_EXPANDER";

esp_err_t test_dev_gpio_expander(void)
{
    void *device_handle = NULL;
    ESP_RETURN_ON_ERROR(esp_board_manager_get_device_handle(BMGR_TEST_NAME_GPIO_EXPANDER, &device_handle),
                        TAG, "Failed to get GPIO expander");
    const dev_gpio_expander_handles_t *handles = device_handle;
    ESP_RETURN_ON_FALSE(handles && handles->expander_handle, ESP_ERR_INVALID_STATE, TAG, "No active GPIO expander driver");
    return esp_io_expander_print_state(handles->expander_handle);
}
