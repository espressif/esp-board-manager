/*
 * SPDX-FileCopyrightText: 2025 Espressif Systems (Shanghai) CO., LTD
 * SPDX-License-Identifier: LicenseRef-Espressif-Modified-MIT
 *
 * See LICENSE file for details.
 */

#include <dirent.h>
#include <errno.h>
#include <stdbool.h>
#include <stdio.h>
#include <string.h>
#include <sys/stat.h>
#include "esp_err.h"
#include "esp_log.h"
#include "sdmmc_cmd.h"
#include "dev_fs_fat.h"
#include "esp_board_device.h"
#include "esp_board_manager.h"
#include "bmgr_test_names.h"
#include "test_dev_fs_fat.h"

static const char *TAG = "TEST_FS_FAT";

static esp_err_t verify_file(const char *path)
{
    static const char data[] = "Hello FS_FAT!\n";
    const size_t len = sizeof(data) - 1;
    FILE *file = fopen(path, "wb");
    if (file == NULL) {
        ESP_LOGE(TAG, "Failed to create %s: %s", path, strerror(errno));
        return ESP_FAIL;
    }
    size_t written = fwrite(data, 1, len, file);
    if (fclose(file) != 0 || written != len) {
        ESP_LOGE(TAG, "Failed to write or close %s", path);
        return ESP_FAIL;
    }
    ESP_LOGI(TAG, "Test file written successfully");

    file = fopen(path, "rb");
    if (file == NULL) {
        ESP_LOGE(TAG, "Failed to open %s for reading: %s", path, strerror(errno));
        return ESP_FAIL;
    }
    /* Read one extra byte so a matching prefix cannot hide trailing data. */
    char buf[sizeof(data)];
    size_t bytes_read = fread(buf, 1, sizeof(buf), file);
    int read_error = ferror(file);
    if (fclose(file) != 0 || read_error) {
        ESP_LOGE(TAG, "Failed to read or close %s", path);
        return ESP_FAIL;
    }
    if (bytes_read != len || memcmp(buf, data, len) != 0) {
        ESP_LOGE(TAG, "File content verification failed for %s", path);
        return ESP_FAIL;
    }
    ESP_LOGI(TAG, "File content verification passed");
    return ESP_OK;
}

static esp_err_t test_mount(const char *mount_point)
{
    char path[300];
    int n = snprintf(path, sizeof(path), "%s/test_fs_fat.txt", mount_point);
    if (n < 0 || (size_t)n >= sizeof(path)) {
        ESP_LOGE(TAG, "Invalid test file path");
        return ESP_ERR_INVALID_SIZE;
    }
    esp_err_t ret = verify_file(path);
    if (ret != ESP_OK) {
        return ret;
    }

    ESP_LOGI(TAG, "FS_FAT root directory contents:");
    DIR *dir = opendir(mount_point);
    if (dir == NULL) {
        ESP_LOGE(TAG, "Failed to open directory: %s", strerror(errno));
        return ESP_FAIL;
    }
    while (true) {
        errno = 0;
        struct dirent *entry = readdir(dir);
        if (entry == NULL) {
            if (errno != 0) {
                ESP_LOGE(TAG, "Failed to read directory: %s", strerror(errno));
                ret = ESP_FAIL;
            }
            break;
        }
        struct stat st;
        n = snprintf(path, sizeof(path), "%s/%s", mount_point, entry->d_name);
        if (n >= 0 && (size_t)n < sizeof(path) && stat(path, &st) == 0) {
            ESP_LOGI(TAG, "%s - %ld bytes", entry->d_name, (long)st.st_size);
        } else {
            ESP_LOGI(TAG, "%s", entry->d_name);
        }
    }
    if (closedir(dir) != 0) {
        ESP_LOGE(TAG, "Failed to close directory: %s", strerror(errno));
        ret = ESP_FAIL;
    }
    return ret;
}

esp_err_t test_fs_fat_device(void)
{
    const char *device_name = BMGR_TEST_NAME_FS_FAT;
    esp_err_t ret = esp_board_device_init(device_name);
    if (ret != ESP_OK) {
        ESP_LOGE(TAG, "Failed to initialize %s: %s", device_name, esp_err_to_name(ret));
        return ret;
    }

    void *device_handle = NULL;
    ret = esp_board_manager_get_device_handle(device_name, &device_handle);
    const dev_fs_fat_handle_t *handle = device_handle;
    if (ret != ESP_OK) {
        ESP_LOGE(TAG, "Failed to get %s handle: %s", device_name, esp_err_to_name(ret));
    } else if (handle == NULL || handle->card == NULL || handle->mount_point == NULL || !handle->mount_point[0]) {
        ESP_LOGE(TAG, "Invalid FAT handle for %s", device_name);
        ret = ESP_ERR_INVALID_STATE;
    } else {
        sdmmc_card_print_info(stdout, handle->card);
        ret = esp_board_device_show(device_name);
        if (ret == ESP_OK) {
            ret = test_mount(handle->mount_point);
        }
    }

    esp_err_t deinit_ret = esp_board_device_deinit(device_name);
    if (deinit_ret != ESP_OK) {
        ESP_LOGE(TAG, "Failed to deinitialize %s: %s", device_name, esp_err_to_name(deinit_ret));
    }
    return ret == ESP_OK ? deinit_ret : ret;
}
