/*
 * SPDX-FileCopyrightText: 2026 Espressif Systems (Shanghai) CO., LTD
 * SPDX-License-Identifier: LicenseRef-Espressif-Modified-MIT
 */

#include <assert.h>
#include <stdbool.h>
#include <stdlib.h>
#include <string.h>
#include "esp_vfs_fat.h"
#include "sd_pwr_ctrl_by_on_chip_ldo.h"
#include "dev_fs_fat.h"
#include "esp_board_device.h"
#include "esp_board_entry.h"
#include "esp_board_periph.h"
#include "periph_spi.h"

struct sd_pwr_ctrl {
    int  channel;
};

static dev_fs_fat_config_t s_config = {
    .name        = "storage",
    .mount_point = "/sdcard",
    .frequency   = 20000,
    .vfs_config  = {.max_files = 4},
};
static periph_spi_handle_t s_spi = {.spi_port = 2};
static sdmmc_card_t *s_card;
static sd_pwr_ctrl_handle_t s_ldo;
static dev_fs_fat_handle_t *s_deinit_handle;
static esp_err_t s_mount_result;
static esp_err_t s_unmount_result;
static int s_mount_calls;
static int s_unmount_calls;
static int s_ldo_creates;
static int s_ldo_deletes;
static int s_spi_refs;
static int s_spi_unrefs;

static esp_err_t mount_card(const char *base_path, const sdmmc_host_t *host,
                            const esp_vfs_fat_mount_config_t *mount_config, sdmmc_card_t **card)
{
    assert(strcmp(base_path, s_config.mount_point) == 0);
    assert(host->max_freq_khz == (int)s_config.frequency);
    assert(mount_config->max_files == (int)s_config.vfs_config.max_files);
    assert(s_card == NULL);
    s_mount_calls++;
    if (s_mount_result != ESP_OK) {
        return s_mount_result;
    }
    s_card = malloc(sizeof(*s_card));
    assert(s_card != NULL);
    *card = s_card;
    return ESP_OK;
}

esp_err_t esp_vfs_fat_sdmmc_mount(const char *base_path, const sdmmc_host_t *host, const void *slot,
                                  const esp_vfs_fat_mount_config_t *mount_config, sdmmc_card_t **card)
{
    const sdmmc_slot_config_t *slot_config = slot;
    assert(host->pwr_ctrl_handle == s_ldo && s_ldo != NULL);
    assert(host->slot == s_config.sub_cfg.sdmmc.slot);
    assert(slot_config->width == s_config.sub_cfg.sdmmc.bus_width);
    return mount_card(base_path, host, mount_config, card);
}

esp_err_t esp_vfs_fat_sdspi_mount(const char *base_path, const sdmmc_host_t *host, const sdspi_device_config_t *slot,
                                  const esp_vfs_fat_mount_config_t *mount_config, sdmmc_card_t **card)
{
    assert(s_spi_refs == 1 && s_spi_unrefs == 0);
    assert(host->slot == s_spi.spi_port && slot->host_id == s_spi.spi_port);
    assert(slot->gpio_cs == s_config.sub_cfg.spi.cs_gpio_num);
    return mount_card(base_path, host, mount_config, card);
}

esp_err_t esp_vfs_fat_sdcard_unmount(const char *base_path, sdmmc_card_t *card)
{
    assert(s_unmount_calls == 0);
    assert(s_card != NULL && card == s_card);
    assert(strcmp(base_path, s_config.mount_point) == 0);
    s_unmount_calls++;
    /* The driver frees the card before returning the path unregister result. */
    free(card);
    s_card = NULL;
    return s_unmount_result;
}

static void assert_card_released(void)
{
    assert(s_card == NULL);
    if (s_deinit_handle != NULL) {
        assert(s_unmount_calls == 1);
        assert(s_deinit_handle->card == NULL && s_deinit_handle->mount_point == NULL);
    }
}

esp_err_t sd_pwr_ctrl_new_on_chip_ldo(const sd_pwr_ctrl_ldo_config_t *config, sd_pwr_ctrl_handle_t *ldo)
{
    assert(config->ldo_chan_id == s_config.sub_cfg.sdmmc.ldo_chan_id);
    assert(s_ldo == NULL);
    s_ldo = malloc(sizeof(*s_ldo));
    assert(s_ldo != NULL);
    s_ldo->channel = config->ldo_chan_id;
    *ldo = s_ldo;
    s_ldo_creates++;
    return ESP_OK;
}

esp_err_t sd_pwr_ctrl_del_on_chip_ldo(sd_pwr_ctrl_handle_t ldo)
{
    assert(ldo != NULL && ldo == s_ldo);
    assert(ldo->channel == s_config.sub_cfg.sdmmc.ldo_chan_id);
    assert_card_released();
    free(ldo);
    s_ldo = NULL;
    s_ldo_deletes++;
    return ESP_OK;
}

esp_err_t esp_board_periph_ref_handle(const char *name, void **handle)
{
    assert(strcmp(name, s_config.sub_cfg.spi.spi_bus_name) == 0);
    s_spi_refs++;
    *handle = &s_spi;
    return ESP_OK;
}

esp_err_t esp_board_periph_unref_handle(const char *name)
{
    assert(strcmp(name, s_config.sub_cfg.spi.spi_bus_name) == 0);
    assert(s_spi_refs == 1 && s_spi_unrefs == 0);
    assert_card_released();
    s_spi_unrefs++;
    return ESP_OK;
}

esp_err_t esp_board_device_get_config_by_handle(void *device_handle, void **config)
{
    assert(device_handle == s_deinit_handle && s_deinit_handle != NULL);
    *config = &s_config;
    return ESP_OK;
}

int main(int argc, char **argv)
{
    assert(argc == 3);
    s_config.sub_type = argv[1];
    bool is_sdmmc = strcmp(s_config.sub_type, "sdmmc") == 0;
    if (is_sdmmc) {
        s_config.sub_cfg.sdmmc = (dev_fs_fat_sdmmc_sub_config_t) {.slot = 1, .bus_width = 4, .ldo_chan_id = 1};
    } else {
        assert(strcmp(s_config.sub_type, "spi") == 0);
        s_config.sub_cfg.spi = (dev_fs_fat_spi_sub_config_t) {.cs_gpio_num = 10, .spi_bus_name = "spi_master"};
    }
    const esp_board_entry_desc_t *entry = esp_board_entry_find_subtype_desc("fs_fat", s_config.sub_type);
    assert(entry != NULL && entry->init_func != NULL && entry->deinit_func != NULL);

    const char *test = argv[2];
    if (strcmp(test, "null-handle") == 0) {
        assert(entry->deinit_func(NULL) == -1);
        assert(s_mount_calls == 0 && s_unmount_calls == 0);
        assert(s_ldo_creates == 0 && s_ldo_deletes == 0 && s_spi_refs == 0 && s_spi_unrefs == 0);
        return 0;
    }

    bool mount_fails = strcmp(test, "mount-error") == 0;
    bool unmount_fails = strcmp(test, "unmount-error") == 0;
    if (mount_fails) {
        s_mount_result = ESP_ERR_INVALID_STATE;
    } else if (unmount_fails) {
        s_unmount_result = ESP_ERR_INVALID_STATE;
    } else if (strcmp(test, "default-path") == 0) {
        s_config.mount_point = "";
    } else {
        assert(strcmp(test, "normal") == 0);
    }

    void *device_handle = NULL;
    int ret = entry->init_func(&s_config, sizeof(s_config), &device_handle);
    if (mount_fails) {
        assert(ret == -1 && device_handle == NULL && s_unmount_calls == 0);
    } else {
        assert(ret == 0 && device_handle != NULL);
        s_deinit_handle = device_handle;
        assert(s_card != NULL && s_deinit_handle->card == s_card);
        assert(strcmp(s_deinit_handle->mount_point, s_config.mount_point) == 0);
        if (unmount_fails) {
            assert(entry->deinit_func(device_handle) == ESP_FAIL);
            assert_card_released();
            assert(s_ldo_deletes == 0 && s_spi_unrefs == 0);
        }
        assert(entry->deinit_func(device_handle) == 0);
        s_deinit_handle = NULL;
        assert(s_unmount_calls == 1);
    }
    assert(s_mount_calls == 1 && s_card == NULL && s_ldo == NULL);
    assert(s_ldo_creates == is_sdmmc && s_ldo_deletes == is_sdmmc);
    assert(s_spi_refs == !is_sdmmc && s_spi_unrefs == !is_sdmmc);
    return 0;
}
