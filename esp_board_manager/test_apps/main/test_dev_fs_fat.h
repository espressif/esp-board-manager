/*
 * SPDX-FileCopyrightText: 2025 Espressif Systems (Shanghai) CO., LTD
 * SPDX-License-Identifier: LicenseRef-Espressif-Modified-MIT
 *
 * See LICENSE file for details.
 */

#pragma once

#include "esp_err.h"

#ifdef __cplusplus
extern "C" {
#endif  /* __cplusplus */

/**
 * @brief  Verify file I/O and list the root directory of the configured FAT device
 *
 *         Each successful init is paired with one deinit, including on test failure.
 *
 * @return
 *       - ESP_OK    The test and cleanup succeeded.
 *       - ESP_FAIL  File I/O, content verification or directory listing failed.
 *       - Others    The first device or configuration error, or a cleanup error
 *                   if the test succeeded.
 */
esp_err_t test_fs_fat_device(void);

#ifdef __cplusplus
}
#endif  /* __cplusplus */
