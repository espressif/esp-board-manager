/*
 * SPDX-FileCopyrightText: 2026 Espressif Systems (Shanghai) CO., LTD
 * SPDX-License-Identifier: LicenseRef-Espressif-Modified-MIT
 *
 * See LICENSE file for details.
 */

#include <assert.h>
#include <stdint.h>
#include <string.h>
#include "dev_gpio_expander.h"
#include "esp_board_device.h"
#include "esp_board_manager.h"
#include "esp_board_periph.h"
#include "bmgr_test_registry.h"
#include "periph_i2c_internal.h"

static dev_io_expander_config_t cfg = {
    .name              = "gpio_expander",
    .i2c_name          = "i2c_master",
    .i2c_addr_count    = 1,
    .i2c_addr          = {0x58},
    .max_pins          = 10,
    .output_io_mask    = 1,
    .gpio_start_io_num = -1,
};
static esp_io_expander_t expander;
static int refs, creates, deletes, appends, removes, clears, writes;
static int probe_error, unref_error, remove_error;
static int append_error, direction_error, delete_error, factory_error;
static bool mapped;
static uint32_t mapped_start;
static uint32_t expander_count = 10;

esp_err_t esp_board_periph_ref_handle(const char *name, void **handle)
{
    (void)name;
    refs++;
    *handle = &expander;
    return ESP_OK;
}

esp_err_t esp_board_periph_unref_handle(const char *name)
{
    (void)name;
    assert(refs == 1);
    if (unref_error) {
        return unref_error;
    }
    refs--;
    return ESP_OK;
}

esp_err_t i2c_master_probe(i2c_master_bus_handle_t bus, uint16_t addr, int timeout)
{
    (void)bus;
    (void)timeout;
    assert(addr == 0x2C);
    return probe_error;
}

esp_err_t io_expander_factory_entry_t(i2c_master_bus_handle_t bus, uint16_t addr,
                                      esp_io_expander_handle_t *handle)
{
    (void)bus;
    assert(addr == 0x2C);
    creates++;
    expander.config.io_count = expander_count;
    *handle = &expander;
    return factory_error;
}

esp_err_t esp_io_expander_set_dir(esp_io_expander_handle_t handle, uint32_t mask, int dir)
{
    assert(handle == &expander);
    writes++;
    (void)mask;
    (void)dir;
    return direction_error;
}

esp_err_t esp_io_expander_set_level(esp_io_expander_handle_t handle, uint32_t mask, uint8_t level)
{
    assert(handle == &expander);
    writes++;
    (void)mask;
    (void)level;
    return ESP_OK;
}

esp_err_t esp_io_expander_set_output_mode(esp_io_expander_handle_t handle, uint32_t mask, int mode)
{
    assert(handle == &expander);
    writes++;
    (void)mask;
    (void)mode;
    return ESP_OK;
}

esp_err_t esp_io_expander_set_pullupdown(esp_io_expander_handle_t handle, uint32_t mask, int pull)
{
    assert(handle == &expander);
    writes++;
    (void)mask;
    (void)pull;
    return ESP_OK;
}

esp_err_t esp_io_expander_gpio_wrapper_append_handler(esp_io_expander_handle_t handle, uint32_t start)
{
    assert(handle == &expander);
    appends++;
    if (append_error) {
        return append_error;
    }
    assert(!mapped);
    assert(start >= GPIO_NUM_MAX);
    mapped = true;
    mapped_start = start;
    return ESP_OK;
}

esp_err_t esp_io_expander_gpio_wrapper_remove_handler(esp_io_expander_handle_t handle)
{
    assert(handle == &expander);
    assert(mapped);
    removes++;
    if (remove_error) {
        return remove_error;
    }
    mapped = false;
    return ESP_OK;
}

esp_err_t esp_io_expander_del(esp_io_expander_handle_t handle)
{
    assert(handle == &expander);
    assert(!mapped);  /* Never free a handle still reachable by the GPIO wrapper. */
    deletes++;
    return delete_error;
}

esp_err_t esp_board_device_get_config_by_handle(void *handle, void **config)
{
    (void)handle;
    *config = &cfg;
    return ESP_OK;
}

esp_err_t periph_i2c_set_effective_addr_internal(const char *bus, const char *name, uint16_t addr)
{
    (void)bus;
    (void)name;
    assert(addr == 0x58);
    return ESP_OK;
}

esp_err_t periph_i2c_clear_effective_addr_internal(const char *name)
{
    (void)name;
    clears++;
    return ESP_OK;
}

void bmgr_register_gpio_expander_cases(void);

static bmgr_test_case_cb_t run_case;
static void *case_handle;
static int print_error;

esp_err_t bmgr_test_registry_add(const bmgr_test_case_t *cases, size_t count)
{
    assert(count == 1 && strcmp(cases->name, "gpio_expander.io") == 0);
    run_case = cases->run;
    return ESP_OK;
}

esp_err_t esp_board_manager_get_device_handle(const char *name, void **handle)
{
    assert(strcmp(name, cfg.name) == 0);
    *handle = case_handle;
    return ESP_OK;
}

esp_err_t esp_io_expander_print_state(esp_io_expander_handle_t handle)
{
    assert(handle == &expander);
    return print_error;
}

static void test_read_only_case(void)
{
    bmgr_register_gpio_expander_cases();
    assert(run_case && run_case(NULL, 0, NULL) == ESP_ERR_INVALID_STATE);
    assert(dev_gpio_expander_init(&cfg, sizeof(cfg), &case_handle) == 0);
    int before = writes;
    assert(run_case(NULL, 0, NULL) == ESP_OK);
    print_error = -1;
    assert(run_case(NULL, 0, NULL) == print_error);
    assert(writes == before);
    print_error = 0;
    unref_error = -1;
    assert(dev_gpio_expander_deinit(case_handle) != 0);
    assert(run_case(NULL, 0, NULL) == ESP_ERR_INVALID_STATE);
    unref_error = 0;
    assert(dev_gpio_expander_deinit(case_handle) == 0);
    case_handle = NULL;
}

static void expect_invalid_config(dev_io_expander_config_t *invalid)
{
    void *handle = NULL;
    assert(dev_gpio_expander_init(invalid, sizeof(*invalid), &handle) != 0);
    assert(!handle && refs == 0 && creates == 0);
}

static void test_config_validation(void)
{
    dev_io_expander_config_t invalid = cfg;
    invalid.i2c_addr_count = 0;
    expect_invalid_config(&invalid);
    invalid.i2c_addr_count = DEV_IO_EXPANDER_MAX_ADDR_COUNT + 1;
    expect_invalid_config(&invalid);
    invalid.i2c_addr_count = 1;
    invalid.input_io_mask = 1;
    expect_invalid_config(&invalid);
    invalid.input_io_mask = 1U << cfg.max_pins;
    expect_invalid_config(&invalid);
    invalid.input_io_mask = 0;
    invalid.io_pullup_mask = invalid.io_pulldown_mask = 2;
    expect_invalid_config(&invalid);
    invalid.io_pullup_mask = invalid.io_pulldown_mask = 0;
    invalid.output_io_level_mask = 2;
    expect_invalid_config(&invalid);
    invalid.output_io_level_mask = 0;
    invalid.output_io_mode_mask = 2;
    expect_invalid_config(&invalid);
    const uint16_t invalid_addresses[] = {0, 0x59, 0x100};
    for (size_t i = 0; i < sizeof(invalid_addresses) / sizeof(invalid_addresses[0]); i++) {
        dev_io_expander_config_t bad_addr = {
            .name = "gpio_expander",
            .i2c_name = "i2c_master",
            .max_pins = 8,
            .i2c_addr_count = 2,
            .i2c_addr = {0x58, invalid_addresses[i]},
        };
        expect_invalid_config(&bad_addr);
    }
}

static void test_unref_retry(void)
{
    void *handle = NULL;
    assert(dev_gpio_expander_init(&cfg, sizeof(cfg), &handle) == 0);
    dev_gpio_expander_handles_t *handles = handle;
    assert(handles && handles->expander_handle == &expander);
    assert(*(esp_io_expander_handle_t *)handle == &expander);  /* Earlier board packages. */
    int before_deletes = deletes;
    int before_clears = clears;
    int before_removes = removes;
    unref_error = -1;
    assert(dev_gpio_expander_deinit(handle) != 0);
    assert(refs == 1 && !mapped && handles->expander_handle == NULL);
    unref_error = 0;
    assert(dev_gpio_expander_deinit(handle) == 0);
    assert(refs == 0 && deletes == before_deletes + 1 && clears == before_clears + 1);
    assert(removes == before_removes + (cfg.gpio_mapping_enabled ? 1 : 0));
}

#if CONFIG_IO_EXPANDER_ENABLE_GPIO_API_WRAPPER
static void test_mapping_cleanup_retry(void)
{
    void *handle = NULL;
    assert(dev_gpio_expander_init(&cfg, sizeof(cfg), &handle) == 0 && mapped);
    dev_gpio_expander_handles_t *handles = handle;
    int before = deletes;
    remove_error = -1;
    assert(dev_gpio_expander_deinit(handle) != 0);
    assert(refs == 1 && mapped && deletes == before && handles->expander_handle == &expander);
    remove_error = 0;
    delete_error = append_error = -1;
    assert(dev_gpio_expander_deinit(handle) != 0);
    assert(!mapped && refs == 1 && handles->expander_handle == NULL);
    int after_remove = removes;
    delete_error = append_error = 0;
    assert(dev_gpio_expander_deinit(handle) == 0);
    assert(!mapped && refs == 0 && removes == after_remove && deletes == before + 2);
}
#endif  /* CONFIG_IO_EXPANDER_ENABLE_GPIO_API_WRAPPER */

int main(int argc, char **argv)
{
    if (argc == 2) {
        cfg.gpio_mapping_enabled = false;
        if (strcmp(argv[1], "failed-unref-cleanup") == 0) {
            probe_error = unref_error = -1;
            void *retained = NULL;
            assert(dev_gpio_expander_init(&cfg, sizeof(cfg), &retained) != 0);
            assert(retained && !((dev_gpio_expander_handles_t *)retained)->expander_handle);
            assert(refs == 1 && creates == 0 && deletes == 0);
            return 0;
        }
        if (strcmp(argv[1], "failed-direction-cleanup") == 0) {
            direction_error = -1;
        } else if (strcmp(argv[1], "failed-factory-cleanup") == 0) {
            factory_error = -1;
#if CONFIG_IO_EXPANDER_ENABLE_GPIO_API_WRAPPER
        } else if (strcmp(argv[1], "failed-mapping-cleanup") == 0) {
            cfg.gpio_mapping_enabled = true;
            append_error = -1;
#endif  /* CONFIG_IO_EXPANDER_ENABLE_GPIO_API_WRAPPER */
        } else {
            return 2;
        }
        delete_error = -1;
        void *retained = NULL;
        assert(dev_gpio_expander_init(&cfg, sizeof(cfg), &retained) != 0);
        assert(retained != NULL);
        assert(((dev_gpio_expander_handles_t *)retained)->expander_handle == &expander);
        assert(refs == 1 && creates == 1 && deletes == 1 && !mapped);
        /* BMGR retains this handle until restart; this process models that boundary. */
        return 0;
    }
    test_config_validation();
    test_read_only_case();
    test_unref_retry();
    dev_io_expander_config_t full = {
        .name = "gpio_expander", .i2c_name = "i2c_master", .max_pins = 32, .i2c_addr_count = 1, .i2c_addr = {0x58}, .output_io_mask = 1U << 31, .output_io_level_mask = 1U << 31,
    };
    void *handle = NULL;
    expander_count = 32;
    assert(dev_gpio_expander_init(&full, sizeof(full), &handle) == 0);
    assert(dev_gpio_expander_deinit(handle) == 0);
    expander_count = 10;
    handle = NULL;
    assert(dev_gpio_expander_init(&cfg, sizeof(cfg), &handle) == 0);
    assert(handle && !mapped && appends == 0 && refs == 1);
    assert(dev_gpio_expander_deinit(handle) == 0);
    assert(refs == 0);
    handle = NULL;
    assert(dev_gpio_expander_init(&cfg, -1, &handle) != 0);

    factory_error = -1;
    int before_factory_cleanup = deletes;
    assert(dev_gpio_expander_init(&cfg, sizeof(cfg), &handle) != 0);
    assert(!handle && refs == 0 && deletes == before_factory_cleanup + 1);
    factory_error = 0;

    cfg.gpio_mapping_enabled = true;
    handle = NULL;
#if CONFIG_IO_EXPANDER_ENABLE_GPIO_API_WRAPPER
    assert(dev_gpio_expander_init(&cfg, sizeof(cfg), &handle) == 0);
    assert(mapped && mapped_start == GPIO_NUM_MAX && refs == 1);
    assert(dev_gpio_expander_deinit(handle) == 0);
    assert(!mapped && refs == 0);

    expander_count = 12;
    handle = NULL;
    int before_mismatch = appends;
    assert(dev_gpio_expander_init(&cfg, sizeof(cfg), &handle) != 0);
    assert(!handle && !mapped && refs == 0 && appends == before_mismatch);
    expander_count = 10;

    cfg.gpio_start_io_num = 64;
    test_unref_retry();
    test_mapping_cleanup_retry();
    handle = NULL;
    assert(dev_gpio_expander_init(&cfg, sizeof(cfg), &handle) == 0);
    assert(mapped && mapped_start == 64);
    delete_error = -1;
    assert(dev_gpio_expander_deinit(handle) != 0);
    assert(mapped && mapped_start == 64 && refs == 1);
    delete_error = 0;
    assert(dev_gpio_expander_deinit(handle) == 0);
    assert(!mapped && refs == 0);

    int before = deletes;
    append_error = -1;
    handle = NULL;
    assert(dev_gpio_expander_init(&cfg, sizeof(cfg), &handle) != 0);
    assert(!handle && !mapped && refs == 0 && deletes == before + 1);
    append_error = 0;

    before = appends;
    direction_error = -1;
    assert(dev_gpio_expander_init(&cfg, sizeof(cfg), &handle) != 0);
    assert(!handle && !mapped && refs == 0 && appends == before);
    direction_error = 0;

    cfg.gpio_start_io_num = GPIO_NUM_MAX - 1;
    assert(dev_gpio_expander_init(&cfg, sizeof(cfg), &handle) != 0);
    assert(!handle && !mapped && refs == 0);
#else
    int before = creates;
    assert(dev_gpio_expander_init(&cfg, sizeof(cfg), &handle) != 0);
    assert(!handle && refs == 0 && creates == before && appends == 0);
#endif  /* CONFIG_IO_EXPANDER_ENABLE_GPIO_API_WRAPPER */
    assert(dev_gpio_expander_init(&cfg, 0, &handle) != 0);
    assert(refs == 0);
    return 0;
}
