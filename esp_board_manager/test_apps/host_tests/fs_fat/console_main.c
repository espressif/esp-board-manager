/*
 * SPDX-FileCopyrightText: 2026 Espressif Systems (Shanghai) CO., LTD
 * SPDX-License-Identifier: LicenseRef-Espressif-Modified-MIT
 */

#include <assert.h>
#include <dirent.h>
#include <errno.h>
#include <stdio.h>
#include <string.h>
#include "dev_fs_fat.h"
#include "esp_board_manager.h"
#include "bmgr_test_names.h"
#include "bmgr_test_registry.h"

static sdmmc_card_t s_card;
static dev_fs_fat_handle_t s_handle = {.card = &s_card, .mount_point = "card"};
static const char *s_fault;
static int s_init_calls;
static int s_deinit_calls;

static bool fault(const char *name)
{
    return strcmp(s_fault, name) == 0;
}

esp_err_t esp_board_device_init(const char *name)
{
    assert(strcmp(name, BMGR_TEST_NAME_FS_FAT) == 0);
    s_init_calls++;
    return fault("mount") ? ESP_ERR_INVALID_STATE : ESP_OK;
}

esp_err_t esp_board_manager_get_device_handle(const char *name, void **out)
{
    assert(strcmp(name, BMGR_TEST_NAME_FS_FAT) == 0);
    if (fault("handle") || fault("handle-and-cleanup")) {
        return ESP_ERR_NOT_FOUND;
    }
    if (fault("null-card")) {
        s_handle.card = NULL;
    }
    *out = fault("null-handle") ? NULL : &s_handle;
    return ESP_OK;
}

esp_err_t esp_board_device_show(const char *name)
{
    assert(strcmp(name, BMGR_TEST_NAME_FS_FAT) == 0);
    return ESP_OK;
}

esp_err_t esp_board_device_deinit(const char *name)
{
    assert(strcmp(name, BMGR_TEST_NAME_FS_FAT) == 0);
    s_deinit_calls++;
    return fault("cleanup") || fault("handle-and-cleanup") ? ESP_ERR_INVALID_STATE : ESP_OK;
}

void sdmmc_card_print_info(FILE *stream, const sdmmc_card_t *card)
{
    assert(stream == stdout && card == &s_card);
}

/* fs.fat manages its own references, so the registry must not acquire another. */
bool esp_board_manager_check_name(const char *name)
{
    (void)name;
    return true;
}

esp_err_t bmgr_test_target_init(const char *name)
{
    return esp_board_device_init(name);
}

esp_err_t bmgr_test_target_deinit(const char *name)
{
    return esp_board_device_deinit(name);
}

/* Restrict file I/O to the temporary test mount. */
FILE *__real_fopen(const char *path, const char *mode);
FILE *__wrap_fopen(const char *path, const char *mode)
{
    assert(strcmp(path, "card/test_fs_fat.txt") == 0);
    if ((fault("create") && mode[0] == 'w') || (fault("reopen") && mode[0] == 'r')) {
        errno = EIO;
        return NULL;
    }
    return __real_fopen(path, mode);
}

size_t __real_fwrite(const void *data, size_t size, size_t count, FILE *file);
size_t __wrap_fwrite(const void *data, size_t size, size_t count, FILE *file)
{
    if (fault("short-write") && count > 0) {
        count--;
    }
    return __real_fwrite(data, size, count, file);
}

int __real_fclose(FILE *file);
int __wrap_fclose(FILE *file)
{
    int ret = __real_fclose(file);
    static int close_count;
    close_count++;
    if ((fault("close") && close_count == 1) || (fault("read-close") && close_count == 2)) {
        errno = EIO;
        return EOF;
    }
    return ret;
}

size_t __real_fread(void *data, size_t size, size_t count, FILE *file);
size_t __wrap_fread(void *data, size_t size, size_t count, FILE *file)
{
    size_t read = __real_fread(data, size, count, file);
    if (fault("corrupt") && read > 0) {
        ((char *)data)[0] ^= 1;
    } else if (fault("trailing-data") && size == 1 && read < count) {
        ((char *)data)[read++] = '\0';
    }
    return read;
}

DIR *__real_opendir(const char *path);
DIR *__wrap_opendir(const char *path)
{
    assert(strcmp(path, s_handle.mount_point) == 0);
    if (fault("list")) {
        errno = EIO;
        return NULL;
    }
    return __real_opendir(path);
}

int main(int argc, char **argv)
{
    assert(argc == 2);
    s_fault = argv[1];
    bmgr_test_context_t ctx = {0};
    bmgr_register_fs_cases();
    const bmgr_test_case_t *test = bmgr_test_registry_find("fs.fat");
    assert(test != NULL);
    esp_err_t ret = bmgr_test_case_run(&ctx, test, 0, NULL, NULL);
    assert(s_init_calls == 1 && s_deinit_calls == !fault("mount"));
    assert((ret == ESP_OK) == fault("normal"));
    return 0;
}
