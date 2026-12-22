/*
 * SPDX-FileCopyrightText: 2026 Espressif Systems (Shanghai) CO., LTD
 * SPDX-License-Identifier: LicenseRef-Espressif-Modified-MIT
 */

#include <assert.h>
#include <stdbool.h>
#include <stdlib.h>
#include <string.h>
#include "esp_lcd_panel_interface.h"
#include "esp_lcd_panel_ops.h"
#include "esp_log.h"
#include "dev_display_lcd.h"
#include "esp_board_device.h"
#include "esp_board_entry.h"

typedef enum {
    PANEL_RESET        = 1 << 0,
    PANEL_INIT         = 1 << 1,
    PANEL_MIRROR       = 1 << 2,
    PANEL_SWAP_XY      = 1 << 3,
    PANEL_SET_GAP      = 1 << 4,
    PANEL_INVERT_COLOR = 1 << 5,
    PANEL_DISPLAY_ON   = 1 << 6,
} panel_op_t;

static dev_display_lcd_config_t s_config = {
    .name     = "display",
    .chip     = "ek79007",
    .sub_type = ESP_BOARD_DEVICE_LCD_SUB_TYPE_DSI,
};
static esp_lcd_panel_t s_panel;
static dev_display_lcd_handles_t *s_handle;
static unsigned s_calls;
static int s_deinit_calls;
static int s_deinit_result;
static int s_config_lookups;
static bool s_missing_handle;
static bool s_missing_panel;
static esp_err_t s_optional_result;
static esp_err_t s_gap_result;

static bool record_op(esp_lcd_panel_t *panel, panel_op_t op, bool supported, const char *name)
{
    assert(panel == &s_panel);
    assert((s_calls & op) == 0);
    if (op == PANEL_RESET) {
        assert(s_calls == 0);
    } else if (op != PANEL_INIT) {
        assert(s_calls & PANEL_INIT);
    }
    s_calls |= op;
    if (!supported) {
        ESP_LOGE("lcd_panel", "%s is not supported", name);
    }
    return supported;
}

esp_err_t esp_lcd_panel_reset(esp_lcd_panel_handle_t panel)
{
    return record_op(panel, PANEL_RESET, panel->reset != NULL, "reset") ? panel->reset(panel) : ESP_ERR_NOT_SUPPORTED;
}

esp_err_t esp_lcd_panel_init(esp_lcd_panel_handle_t panel)
{
    return record_op(panel, PANEL_INIT, panel->init != NULL, "init") ? panel->init(panel) : ESP_ERR_NOT_SUPPORTED;
}

esp_err_t esp_lcd_panel_mirror(esp_lcd_panel_handle_t panel, bool mirror_x, bool mirror_y)
{
    if (!record_op(panel, PANEL_MIRROR, panel->mirror != NULL, "mirror")) {
        return ESP_ERR_NOT_SUPPORTED;
    }
    return panel->mirror(panel, mirror_x, mirror_y);
}

esp_err_t esp_lcd_panel_swap_xy(esp_lcd_panel_handle_t panel, bool swap_axes)
{
    if (!record_op(panel, PANEL_SWAP_XY, panel->swap_xy != NULL, "swap_xy")) {
        return ESP_ERR_NOT_SUPPORTED;
    }
    return panel->swap_xy(panel, swap_axes);
}

esp_err_t esp_lcd_panel_set_gap(esp_lcd_panel_handle_t panel, int x_gap, int y_gap)
{
    if (!record_op(panel, PANEL_SET_GAP, panel->set_gap != NULL, "set_gap")) {
        return ESP_ERR_NOT_SUPPORTED;
    }
    return panel->set_gap(panel, x_gap, y_gap);
}

esp_err_t esp_lcd_panel_invert_color(esp_lcd_panel_handle_t panel, bool invert_color)
{
    if (!record_op(panel, PANEL_INVERT_COLOR, panel->invert_color != NULL, "invert_color")) {
        return ESP_ERR_NOT_SUPPORTED;
    }
    return panel->invert_color(panel, invert_color);
}

esp_err_t esp_lcd_panel_disp_on_off(esp_lcd_panel_handle_t panel, bool on)
{
    if (!record_op(panel, PANEL_DISPLAY_ON, panel->disp_on_off != NULL, "disp_on_off")) {
        return ESP_ERR_NOT_SUPPORTED;
    }
    return panel->disp_on_off(panel, on);
}

static esp_err_t panel_succeed(esp_lcd_panel_t *panel)
{
    assert(panel == &s_panel);
    return ESP_OK;
}

static esp_err_t panel_fail(esp_lcd_panel_t *panel)
{
    assert(panel == &s_panel);
    return ESP_FAIL;
}

static esp_err_t panel_mirror(esp_lcd_panel_t *panel, bool mirror_x, bool mirror_y)
{
    assert(panel == &s_panel && mirror_x == s_config.mirror_x && mirror_y == s_config.mirror_y);
    return s_optional_result;
}

static esp_err_t panel_swap_xy(esp_lcd_panel_t *panel, bool swap_axes)
{
    assert(panel == &s_panel && swap_axes == s_config.swap_xy);
    return s_optional_result;
}

static esp_err_t panel_set_gap(esp_lcd_panel_t *panel, int x_gap, int y_gap)
{
    assert(panel == &s_panel && x_gap == s_config.x_gap && y_gap == s_config.y_gap);
    assert(s_calls & PANEL_SWAP_XY);
    assert((s_calls & (PANEL_INVERT_COLOR | PANEL_DISPLAY_ON)) == 0);
    return s_gap_result;
}

static esp_err_t panel_invert_color(esp_lcd_panel_t *panel, bool invert_color)
{
    assert(panel == &s_panel && invert_color);
    return s_optional_result;
}

static esp_err_t panel_display_on(esp_lcd_panel_t *panel, bool on)
{
    assert(panel == &s_panel && on);
    return s_optional_result;
}

static int init_subtype(void *config, int cfg_size, void **device_handle)
{
    assert(config == &s_config && cfg_size == sizeof(s_config));
    if (!s_missing_handle) {
        s_handle = calloc(1, sizeof(*s_handle));
        assert(s_handle != NULL);
        s_handle->panel_handle = s_missing_panel ? NULL : &s_panel;
        *device_handle = s_handle;
    }
    return 0;
}

int dev_display_lcd_sub_dsi_deinit_with_config(void *device_handle, const dev_display_lcd_config_t *config)
{
    assert(s_handle != NULL && device_handle == s_handle && config == &s_config);
    free(s_handle);
    s_handle = NULL;
    s_deinit_calls++;
    return s_deinit_result;
}

esp_err_t esp_board_device_get_config_by_handle(void *device_handle, void **config)
{
    assert(s_handle != NULL && device_handle == s_handle);
    *config = &s_config;
    s_config_lookups++;
    return ESP_OK;
}

ESP_BOARD_SUBTYPE_ENTRY_IMPLEMENT(display_lcd, dsi, init_subtype, NULL);

int main(int argc, char **argv)
{
    assert(argc == 2);
    const char *test = argv[1];
    s_panel.init = panel_succeed;
    s_panel.mirror = panel_mirror;
    unsigned expected_calls = PANEL_INIT | PANEL_MIRROR;
    int expected_ret = 0;

    if (strcmp(test, "swap-unsupported") == 0) {
        s_config.swap_xy = true;
    } else if (strcmp(test, "mirror-unsupported-off") == 0 || strcmp(test, "mirror-unsupported-on") == 0) {
        s_panel.mirror = NULL;
        s_config.mirror_y = strcmp(test, "mirror-unsupported-on") == 0;
        expected_calls = PANEL_INIT;
    } else if (strcmp(test, "reset-unsupported") == 0) {
        s_config.need_reset = true;
    } else if (strcmp(test, "reset-fails") == 0) {
        s_config.need_reset = true;
        s_panel.reset = panel_fail;
        expected_calls = PANEL_RESET;
        expected_ret = -1;
    } else if (strcmp(test, "invert-unsupported") == 0) {
        s_config.invert_color = true;
    } else if (strcmp(test, "null-panel") == 0 || strcmp(test, "null-subtype-handle") == 0) {
        s_missing_handle = strcmp(test, "null-subtype-handle") == 0;
        s_missing_panel = true;
        expected_calls = 0;
        expected_ret = -1;
    } else if (strcmp(test, "init-unsupported") == 0) {
        s_panel.init = NULL;
        expected_calls = 0;
        expected_ret = -1;
    } else if (strcmp(test, "init-fails") == 0) {
        s_panel.init = panel_fail;
        expected_calls = PANEL_INIT;
        expected_ret = -1;
    } else if (strcmp(test, "init-rollback-fails") == 0) {
        s_panel.init = panel_fail;
        s_deinit_result = -1;
        expected_calls = PANEL_INIT;
        expected_ret = -1;
    } else if (strcmp(test, "supported-options") == 0 || strcmp(test, "optional-ops-fail") == 0) {
        s_config.need_reset = true;
        s_config.invert_color = true;
        s_config.mirror_x = true;
        s_panel.reset = panel_succeed;
        s_panel.swap_xy = panel_swap_xy;
        s_panel.set_gap = panel_set_gap;
        s_panel.invert_color = panel_invert_color;
        s_panel.disp_on_off = panel_display_on;
        if (strcmp(test, "optional-ops-fail") == 0) {
            s_config.swap_xy = true;
            s_optional_result = ESP_FAIL;
        }
        expected_calls |= PANEL_RESET | PANEL_SWAP_XY | PANEL_INVERT_COLOR | PANEL_DISPLAY_ON;
    } else if (strcmp(test, "gap-x-only") == 0 || strcmp(test, "gap-y-only") == 0 || strcmp(test, "gap-xy") == 0
               || strcmp(test, "gap-unsupported") == 0 || strcmp(test, "gap-fails") == 0) {
        s_config.x_gap = strcmp(test, "gap-y-only") == 0 ? 0 : 40;
        s_config.y_gap = strcmp(test, "gap-x-only") == 0 ? 0 : 52;
        s_config.swap_xy = true;
        s_config.invert_color = true;
        s_panel.swap_xy = panel_swap_xy;
        s_panel.invert_color = panel_invert_color;
        s_panel.disp_on_off = panel_display_on;
        expected_calls |= PANEL_SWAP_XY | PANEL_INVERT_COLOR | PANEL_DISPLAY_ON;
        if (strcmp(test, "gap-unsupported") != 0) {
            s_panel.set_gap = panel_set_gap;
            expected_calls |= PANEL_SET_GAP;
        }
        if (strcmp(test, "gap-fails") == 0) {
            s_gap_result = ESP_FAIL;
        }
    } else {
        assert(strcmp(test, "ek79007") == 0);
    }

    void *device_handle = NULL;
    assert(dev_display_lcd_init(&s_config, sizeof(s_config), &device_handle) == expected_ret);
    assert(s_calls == expected_calls);
    assert(s_config_lookups == 0);
    if (expected_ret == 0) {
        assert(device_handle == s_handle && s_handle != NULL && s_deinit_calls == 0);
        assert(dev_display_lcd_deinit(device_handle) == 0);
        assert(s_config_lookups == 1);
    } else if (s_deinit_result != 0) {
        assert(device_handle != NULL);
    } else {
        assert(device_handle == NULL);
    }
    assert(s_handle == NULL && s_deinit_calls == (s_missing_handle ? 0 : 1));
    return 0;
}
