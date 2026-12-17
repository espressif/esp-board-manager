/*
 * SPDX-FileCopyrightText: 2025 Espressif Systems (Shanghai) CO., LTD
 * SPDX-License-Identifier: LicenseRef-Espressif-Modified-MIT
 *
 * See LICENSE file for details.
 */

#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include "esp_log.h"
#include "esp_board_manager.h"
#include "esp_board_device.h"
#include "esp_board_manager_err.h"
#include "esp_board_find_utils.h"
#include "esp_board_runtime_state.h"
#include "periph_i2c_internal.h"
#if CONFIG_ESP_BOARD_DEV_POWER_CTRL_SUPPORT
#include "dev_power_ctrl.h"
#endif  /* CONFIG_ESP_BOARD_DEV_POWER_CTRL_SUPPORT */

static const char *TAG = "BOARD_DEVICE";

static esp_err_t ensure_board_prepared(void)
{
    return esp_board_runtime_prepare();
}

extern ESP_BOARD_TABLE_CONST esp_board_device_desc_t g_esp_board_devices[];
extern esp_board_device_handle_t g_esp_board_device_handles[];

static esp_err_t esp_board_device_deinit_internal(const char *name, bool ignore_dep_check);

esp_err_t __attribute__((weak)) periph_i2c_set_effective_addr_internal(const char *i2c_name,
                                                                       const char *device_name,
                                                                       uint16_t addr)
{
    (void)i2c_name;
    (void)device_name;
    (void)addr;
    return ESP_ERR_NOT_SUPPORTED;
}

esp_err_t __attribute__((weak)) periph_i2c_get_effective_addr_internal(const char *device_name,
                                                                       uint16_t *addr)
{
    (void)device_name;
    (void)addr;
    return ESP_ERR_NOT_SUPPORTED;
}

esp_err_t __attribute__((weak)) periph_i2c_clear_effective_addr_internal(const char *device_name)
{
    (void)device_name;
    return ESP_ERR_NOT_SUPPORTED;
}

void esp_board_device_restore_all_configs(void)
{
    const esp_board_device_desc_t *desc = g_esp_board_devices;

    while (desc && desc->name) {
        (void)esp_board_runtime_clear_app_config(desc->name);
        desc = desc->next;
    }
}

static bool device_is_active(const char *name)
{
    if (esp_board_runtime_is_initialized(name)) {
        return true;
    }
    esp_board_device_handle_t *handle = esp_board_find_device_handle(name);
    return handle != NULL && handle->ref_count > 0;
}

static esp_err_t map_runtime_err_to_device(esp_err_t err)
{
    if (err == ESP_BOARD_ERR_MANAGER_INVALID_ARG) {
        return ESP_BOARD_ERR_DEVICE_INVALID_ARG;
    }
    return err;
}

static void resolve_effective_config(const char *name, const esp_board_device_desc_t *desc,
                                     void **out_cfg, uint16_t *out_cfg_size)
{
    esp_board_runtime_node_t *node = esp_board_runtime_find_node(name);
    if (node != NULL) {
        if (node->app.has_cfg) {
            *out_cfg = node->app.cfg;
            *out_cfg_size = node->app.cfg_size;
            return;
        }
        if (node->board.has_cfg) {
            *out_cfg = node->board.cfg;
            *out_cfg_size = node->board.cfg_size;
            return;
        }
    }
    *out_cfg = (void *)desc->cfg;
    *out_cfg_size = desc->cfg_size;
}

static void resolve_effective_ops(const char *name, const esp_board_device_handle_t *handle,
                                  esp_board_device_init_func *out_init,
                                  esp_board_device_deinit_func *out_deinit)
{
    esp_board_runtime_node_t *node = esp_board_runtime_find_node(name);
    if (node != NULL) {
        if (node->app.has_ops) {
            *out_init = (esp_board_device_init_func)node->app.init_fn;
            *out_deinit = (esp_board_device_deinit_func)node->app.deinit_fn;
            return;
        }
        if (node->board.has_ops) {
            *out_init = (esp_board_device_init_func)node->board.init_fn;
            *out_deinit = (esp_board_device_deinit_func)node->board.deinit_fn;
            return;
        }
    }
    *out_init = handle ? handle->init : NULL;
    *out_deinit = handle ? handle->deinit : NULL;
}

static size_t count_active_device_dependents(const char *name)
{
    size_t dep_refs = 0;
    for (const esp_board_device_desc_t *desc = g_esp_board_devices; desc && desc->name; desc = desc->next) {
        bool supply = desc->power_ctrl_device && strcmp(desc->power_ctrl_device, name) == 0;
        size_t dep_count = 0;
        for (int i = 0; i < desc->depends_on_num; i++) {
            if (strcmp(desc->depends_on[i], name) == 0) {
                dep_count++;
            }
        }
        if (!supply && dep_count == 0) {
            continue;
        }
#if CONFIG_ESP_BOARD_DEV_POWER_CTRL_SUPPORT
        bool holds_supply = supply && esp_board_runtime_get_power_state(desc->name) != ESP_BOARD_POWER_UNBOUND;
#else
        bool holds_supply = false;
#endif  /* CONFIG_ESP_BOARD_DEV_POWER_CTRL_SUPPORT */
        /* A failed driver retains all dependencies. A failure while releasing
         * dependencies leaves only the supply held by this consumer. */
        esp_board_cleanup_failure_t failure = esp_board_runtime_get_failure(desc->name);
        if (failure == ESP_BOARD_CLEANUP_OK) {
            esp_board_device_handle_t *consumer = esp_board_find_device_handle(desc->name);
            if (consumer && consumer->ref_count > 0 && consumer->device_handle) {
                dep_refs += dep_count > 0 ? dep_count : (holds_supply ? 1 : 0);
            }
            continue;
        }
        if (failure == ESP_BOARD_DRIVER_CLEANUP_FAILED && dep_count > 0) {
            dep_refs += dep_count;
        } else if (holds_supply) {
            dep_refs++;
        }
    }
    return dep_refs;
}

static esp_err_t check_active_device_dependents(const char *name)
{
    esp_board_device_handle_t *target = esp_board_find_device_handle(name);
    if (target == NULL) {
        return ESP_OK;
    }
    size_t dep_refs = count_active_device_dependents(name);
    if (dep_refs > 0 && target->ref_count <= dep_refs) {
        return ESP_BOARD_ERR_DEVICE_DEP_IN_USE;
    }
    return ESP_OK;
}

static esp_err_t control_device_power(const char *name, bool power_on, bool acquire);

static bool owns_separate_power_ref(const esp_board_device_desc_t *desc)
{
    if (!desc->power_ctrl_device || esp_board_runtime_get_power_state(desc->name) == ESP_BOARD_POWER_UNBOUND) {
        return false;
    }
    for (int i = 0; i < desc->depends_on_num; i++) {
        if (strcmp(desc->depends_on[i], desc->power_ctrl_device) == 0) {
            return false;
        }
    }
    return true;
}

static esp_err_t release_power_ctrl(const esp_board_device_desc_t *desc, bool acquired)
{
    if (!acquired) {
        return ESP_OK;
    }
    esp_err_t ret = esp_board_device_deinit_internal(desc->power_ctrl_device, true);
    if (ret != ESP_OK) {
        ESP_LOGW(TAG, "Failed to release power control device %s of %s", desc->power_ctrl_device, desc->name);
    }
    return ret;
}

static esp_err_t finish_device_cleanup(const esp_board_device_desc_t *desc, int count, bool separate_power_ref)
{
    /* Keep the supply available while the remaining dependencies clean up. */
    bool release_controller = separate_power_ref;
    esp_err_t result = ESP_OK;
    for (int i = 0; i < count; i++) {
#if CONFIG_ESP_BOARD_DEV_POWER_CTRL_SUPPORT
        if (!release_controller && desc->power_ctrl_device && strcmp(desc->depends_on[i], desc->power_ctrl_device) == 0) {
            release_controller = true;
            continue;
        }
#endif  /* CONFIG_ESP_BOARD_DEV_POWER_CTRL_SUPPORT */
        esp_err_t ret = esp_board_device_deinit_internal(desc->depends_on[i], true);
        if (ret != ESP_OK) {
            ESP_LOGW(TAG, "Failed to release dependency %s of %s", desc->depends_on[i], desc->name);
            if (result == ESP_OK) {
                result = ret;
            }
        }
    }
    if (result == ESP_OK) {
        result = release_power_ctrl(desc, release_controller);
    }
    if (result != ESP_OK) {
        esp_board_runtime_mark_failed(desc->name, ESP_BOARD_DEPENDENCY_CLEANUP_FAILED);
        return result;
    }
    return esp_board_runtime_set_initialized(desc->name, false);
}

static esp_err_t power_on_for_device_init(const esp_board_device_desc_t *desc, bool acquire)
{
    esp_err_t ret = control_device_power(desc->name, true, acquire);
    if (ret != ESP_OK) {
        ESP_LOGW(TAG, "Failed to power on device: %s via power control device: %s", desc->name, desc->power_ctrl_device);
    }
    return ret;
}

esp_err_t esp_board_device_init(const char *name)
{
    ESP_BOARD_RETURN_ON_FALSE(name, ESP_BOARD_ERR_DEVICE_INVALID_ARG, TAG, "name is null");
    esp_err_t ret = esp_board_manager_prepare();
    ESP_BOARD_RETURN_ON_ERROR(ret, TAG, "Board prepare failed before device init");

    /* Find device descriptor */
    const esp_board_device_desc_t *desc = esp_board_find_device_desc(name);
    ESP_BOARD_RETURN_ON_DEVICE_NOT_FOUND(desc, name, TAG, "Device %s not found", name);

    /* Find device handle */
    esp_board_device_handle_t *handle = esp_board_find_device_handle(name);
    ESP_BOARD_RETURN_ON_DEVICE_NOT_FOUND(handle, name, TAG, "Device handle %s not found", name);

    /* Existing reference fast path; concurrent init/deinit of this device is not supported. */
    if (handle->ref_count == UINT8_MAX) {
        ESP_LOGE(TAG, "Device %s reference count limit reached", name);
        return ESP_ERR_INVALID_STATE;
    }
    if (handle->ref_count > 0) {
        esp_board_runtime_power_state_t state = desc->power_ctrl_device ? esp_board_runtime_get_power_state(name) : ESP_BOARD_POWER_UNBOUND;
        if (desc->power_ctrl_device && state != ESP_BOARD_POWER_ON &&
            esp_board_runtime_get_failure(desc->power_ctrl_device)) {
            return ESP_ERR_INVALID_STATE;
        }
        handle->ref_count++;
        if (desc->power_ctrl_device && state != ESP_BOARD_POWER_ON) {
            if (power_on_for_device_init(desc, state == ESP_BOARD_POWER_UNBOUND) == ESP_OK) {
                esp_board_runtime_set_power_state(name, ESP_BOARD_POWER_ON);
            } else if (esp_board_runtime_get_failure(desc->power_ctrl_device)) {
                if (handle->ref_count > 1) {
                    handle->ref_count--;
                } else if (handle->ref_count == 1) {
                    (void)esp_board_device_deinit_internal(name, false);
                }
                return ESP_ERR_INVALID_STATE;
            }
        }
        ESP_LOGI(TAG, "Device %s already initialized, ref_count: %d", name, handle->ref_count);
        return ESP_OK;
    }

    /* Reserve the record before acquiring dependencies. Even if rollback fails,
     * recording the failure must not require a new allocation. */
    esp_board_device_init_func init_fn = NULL;
    esp_board_device_deinit_func deinit_fn = NULL;
    void *cfg = NULL;
    uint16_t cfg_size = 0;
    ret = esp_board_runtime_lock();
    ESP_BOARD_RETURN_ON_ERROR(ret, TAG, "Failed to lock runtime for device init: %s", name);
    if (esp_board_runtime_is_initialized_unlocked(name)) {
        esp_board_runtime_unlock();
        return ESP_ERR_INVALID_STATE;
    }
    resolve_effective_ops(name, handle, &init_fn, &deinit_fn);
    resolve_effective_config(name, desc, &cfg, &cfg_size);
    if (!init_fn) {
        esp_board_runtime_unlock();
        ESP_LOGE(TAG, "No init function for device: %s", name);
        return ESP_BOARD_ERR_DEVICE_NO_INIT;
    }
    if (cfg != NULL && cfg_size != desc->cfg_size) {
        esp_board_runtime_unlock();
        ESP_LOGE(TAG, "Device %s effective config size %u does not match descriptor size %u", name, cfg_size, desc->cfg_size);
        return ESP_ERR_INVALID_SIZE;
    }
    ret = esp_board_runtime_set_initialized_unlocked(name, true);
    esp_board_runtime_unlock();
    ESP_BOARD_RETURN_ON_ERROR(ret, TAG, "Failed to mark device initialized: %s", name);

    ret = esp_board_runtime_set_bound_deinit(name, (void *)deinit_fn);
    if (ret != ESP_OK) {
        (void)esp_board_runtime_set_initialized(name, false);
        return ret;
    }

    bool power_ctrl_acquired = false;
    if (desc->power_ctrl_device && power_on_for_device_init(desc, true) == ESP_OK) {
        power_ctrl_acquired = true;
        esp_board_runtime_set_power_state(name, ESP_BOARD_POWER_ON);
    } else if (desc->power_ctrl_device && esp_board_runtime_get_failure(desc->power_ctrl_device)) {
        (void)esp_board_runtime_set_initialized(name, false);
        return ESP_ERR_INVALID_STATE;
    }

    /* Dependencies own their references until rollback or final deinit. */
    for (int i = 0; i < desc->depends_on_num; i++) {
        bool controller = desc->power_ctrl_device && strcmp(desc->depends_on[i], desc->power_ctrl_device) == 0;
        if (controller && power_ctrl_acquired) {
            /* Transfer the reference to depends_on instead of acquiring it twice. */
            power_ctrl_acquired = false;
            continue;
        }
        ret = esp_board_device_init(desc->depends_on[i]);
        if (ret != ESP_OK) {
            ESP_LOGE(TAG, "Failed to init dependency %s for device %s", desc->depends_on[i], name);
            (void)finish_device_cleanup(desc, i, power_ctrl_acquired);
            return ret;
        }
        if (controller) {
            /* The dependency was acquired even though automatic power-on failed. */
            esp_board_runtime_set_power_state(name, ESP_BOARD_POWER_OFF);
        }
    }

    ret = init_fn(cfg, (int)cfg_size, &handle->device_handle);
    if (ret != ESP_OK) {
        ESP_LOGE(TAG, "Failed to init device: %s", name);
        if (handle->device_handle == NULL) {
            (void)finish_device_cleanup(desc, desc->depends_on_num, owns_separate_power_ref(desc));
        } else {
            esp_board_runtime_mark_failed(name, ESP_BOARD_DRIVER_CLEANUP_FAILED);
        }
        return ret;
    }

    handle->ref_count = 1;
    ESP_LOGD(TAG, "initialized device %s ref_count: %d device_handle:%p", name, handle->ref_count, handle->device_handle);
    return ESP_OK;
}

esp_err_t esp_board_device_get_handle(const char *name, void **device_handle)
{
    ESP_BOARD_RETURN_ON_FALSE(name && device_handle, ESP_BOARD_ERR_DEVICE_INVALID_ARG, TAG, "Invalid args");
    *device_handle = NULL;
    esp_err_t prepare_ret = ensure_board_prepared();
    ESP_BOARD_RETURN_ON_ERROR(prepare_ret, TAG, "Board prepare failed before device handle lookup");

    /* Find device handle */
    esp_board_device_handle_t *handle = esp_board_find_device_handle(name);
    ESP_BOARD_RETURN_ON_DEVICE_NOT_FOUND(handle, name, TAG, "Device handle %s not found", name);
    if (handle->device_handle == NULL || handle->ref_count == 0) {
        ESP_LOGE(TAG, "Device %s has no active handle", name);
        return ESP_BOARD_ERR_DEVICE_NO_HANDLE;
    }
    *device_handle = handle->device_handle;
    ESP_LOGI(TAG, "Device handle %s found, Handle: %p TO: %p", name, handle->device_handle, *device_handle);
    return ESP_OK;
}

esp_err_t esp_board_device_get_config(const char *name, void **config)
{
    ESP_BOARD_RETURN_ON_FALSE(name && config, ESP_BOARD_ERR_DEVICE_INVALID_ARG, TAG, "Invalid args");
    esp_err_t prepare_ret = ensure_board_prepared();
    ESP_BOARD_RETURN_ON_ERROR(prepare_ret, TAG, "Board prepare failed before device config lookup");

    /* Find device descriptor */
    const esp_board_device_desc_t *desc = esp_board_find_device_desc(name);
    ESP_BOARD_RETURN_ON_DEVICE_NOT_FOUND(desc, name, TAG, "Device descriptor %s not found", name);

    void *cfg = NULL;
    uint16_t cfg_size = 0;
    esp_err_t lock_ret = esp_board_runtime_lock();
    ESP_BOARD_RETURN_ON_ERROR(lock_ret, TAG, "Failed to lock runtime for device config lookup");
    resolve_effective_config(name, desc, &cfg, &cfg_size);
    esp_board_runtime_unlock();
    if (cfg == NULL) {
        ESP_LOGW(TAG, "Device %s has no config", name);
        *config = NULL;
        return ESP_BOARD_ERR_DEVICE_NOT_SUPPORTED;
    }

    *config = cfg;
    ESP_LOGI(TAG, "Device %s config found: %p (size: %d)", name, cfg, cfg_size);
    return ESP_OK;
}

esp_err_t esp_board_device_get_config_by_handle(void *device_handle, void **config)
{
    if (device_handle == NULL || config == NULL) {
        ESP_LOGE(TAG, "Invalid parameters");
        return ESP_BOARD_ERR_DEVICE_INVALID_ARG;
    }
    esp_err_t prepare_ret = ensure_board_prepared();
    ESP_BOARD_RETURN_ON_ERROR(prepare_ret, TAG, "Board prepare failed before device handle lookup");
    *config = NULL;
    const esp_board_device_handle_t *board_device = esp_board_device_find_by_handle(device_handle);
    if (board_device == NULL) {
        ESP_LOGE(TAG, "Device handle[%p] not found", device_handle);
        return ESP_BOARD_ERR_DEVICE_NOT_FOUND;
    }
    esp_err_t ret = esp_board_device_get_config(board_device->name, config);
    if (ret != ESP_OK) {
        ESP_LOGE(TAG, "Get device %s config failed", board_device->name);
        return ret;
    }
    return ESP_OK;
}

esp_err_t esp_board_device_set_ops(const char *name, esp_board_device_init_func init, esp_board_device_deinit_func deinit)
{
    ESP_BOARD_RETURN_ON_FALSE(name && init && deinit, ESP_BOARD_ERR_DEVICE_INVALID_ARG, TAG, "Invalid args");
    esp_err_t prepare_ret = ensure_board_prepared();
    ESP_BOARD_RETURN_ON_ERROR(prepare_ret, TAG, "Board prepare failed before device ops update");

    const esp_board_device_desc_t *desc = esp_board_find_device_desc(name);
    ESP_BOARD_RETURN_ON_DEVICE_NOT_FOUND(desc, name, TAG, "Device %s not found", name);

    if (device_is_active(name)) {
        return ESP_ERR_INVALID_STATE;
    }

    return map_runtime_err_to_device(esp_board_runtime_set_ops(name, (void *)init, (void *)deinit));
}

esp_err_t esp_board_device_override_config(const char *name, const void *config, uint16_t config_size)
{
    ESP_BOARD_RETURN_ON_FALSE(name && config && config_size, ESP_BOARD_ERR_DEVICE_INVALID_ARG, TAG, "Invalid args");
    esp_err_t prepare_ret = ensure_board_prepared();
    ESP_BOARD_RETURN_ON_ERROR(prepare_ret, TAG, "Board prepare failed before device config update");

    const esp_board_device_desc_t *desc = esp_board_find_device_desc(name);
    ESP_BOARD_RETURN_ON_DEVICE_NOT_FOUND(desc, name, TAG, "Device %s not found", name);

    if (device_is_active(name)) {
        return ESP_ERR_INVALID_STATE;
    }

    return map_runtime_err_to_device(esp_board_runtime_copy_config(name, config, config_size));
}

esp_err_t esp_board_device_restore_config(const char *name)
{
    ESP_BOARD_RETURN_ON_FALSE(name, ESP_BOARD_ERR_DEVICE_INVALID_ARG, TAG, "name is null");
    esp_err_t prepare_ret = ensure_board_prepared();
    ESP_BOARD_RETURN_ON_ERROR(prepare_ret, TAG, "Board prepare failed before device config restore");

    const esp_board_device_desc_t *desc = esp_board_find_device_desc(name);
    ESP_BOARD_RETURN_ON_DEVICE_NOT_FOUND(desc, name, TAG, "Device %s not found", name);

    if (device_is_active(name)) {
        return ESP_ERR_INVALID_STATE;
    }

    esp_err_t ret = esp_board_runtime_clear_app_config(name);
    if (ret == ESP_ERR_NOT_FOUND) {
        ESP_LOGW(TAG, "Config override for device %s not found", name);
        return ESP_ERR_NOT_FOUND;
    }
    ESP_BOARD_RETURN_ON_ERROR(ret, TAG, "Failed to restore config for device: %s", name);
    ESP_LOGI(TAG, "Config override reset for device %s", name);
    return ESP_OK;
}

esp_err_t esp_board_device_restore_ops(const char *name)
{
    ESP_BOARD_RETURN_ON_FALSE(name, ESP_BOARD_ERR_DEVICE_INVALID_ARG, TAG, "name is null");
    esp_err_t prepare_ret = ensure_board_prepared();
    ESP_BOARD_RETURN_ON_ERROR(prepare_ret, TAG, "Board prepare failed before device ops restore");

    const esp_board_device_desc_t *desc = esp_board_find_device_desc(name);
    ESP_BOARD_RETURN_ON_DEVICE_NOT_FOUND(desc, name, TAG, "Device %s not found", name);

    if (device_is_active(name)) {
        return ESP_ERR_INVALID_STATE;
    }

    esp_err_t ret = esp_board_runtime_clear_app_ops(name);
    if (ret == ESP_ERR_NOT_FOUND) {
        ESP_LOGW(TAG, "Ops override for device %s not found", name);
        return ESP_ERR_NOT_FOUND;
    }
    ESP_BOARD_RETURN_ON_ERROR(ret, TAG, "Failed to restore ops for device: %s", name);
    ESP_LOGI(TAG, "Ops override reset for device %s", name);
    return ESP_OK;
}

esp_err_t esp_board_device_get_i2c_effective_addr(const char *device_name, uint16_t *addr)
{
    ESP_BOARD_RETURN_ON_FALSE(device_name && addr, ESP_BOARD_ERR_DEVICE_INVALID_ARG, TAG, "Invalid args");
    esp_err_t ret = ensure_board_prepared();
    ESP_BOARD_RETURN_ON_ERROR(ret, TAG, "Board prepare failed before I2C address lookup");

    const esp_board_device_desc_t *desc = esp_board_find_device_desc(device_name);
    ESP_BOARD_RETURN_ON_DEVICE_NOT_FOUND(desc, device_name, TAG, "Device %s not found", device_name);

    ret = periph_i2c_get_effective_addr_internal(device_name, addr);
    if (ret == ESP_OK) {
        return ESP_OK;
    }
    if (ret == ESP_ERR_INVALID_ARG) {
        return ESP_BOARD_ERR_DEVICE_INVALID_ARG;
    }
    return ESP_BOARD_ERR_DEVICE_NOT_SUPPORTED;
}

static esp_err_t esp_board_device_deinit_internal(const char *name, bool ignore_dep_check)
{
    if (esp_board_runtime_get_prepare_state() == ESP_BOARD_RUNTIME_FAILED) {
        return ESP_ERR_INVALID_STATE;
    }

    ESP_BOARD_RETURN_ON_FALSE(name, ESP_BOARD_ERR_DEVICE_INVALID_ARG, TAG, "name is null");

    /* Find device handle */
    esp_board_device_handle_t *handle = esp_board_find_device_handle(name);
    ESP_BOARD_RETURN_ON_DEVICE_NOT_FOUND(handle, name, TAG, "Device handle %s not found", name);
    if (handle->ref_count == 0) {
        return esp_board_runtime_is_initialized(name) ? ESP_ERR_INVALID_STATE : ESP_OK;
    }
    if (!ignore_dep_check) {
        esp_err_t ret = check_active_device_dependents(name);
        if (ret != ESP_OK) {
            return ret;
        }
    }
    if (handle->ref_count > 1) {
        handle->ref_count--;
        return ESP_OK;
    }

    esp_board_device_deinit_func bound_deinit =
        (esp_board_device_deinit_func)esp_board_runtime_get_bound_deinit(name);
    ESP_BOARD_RETURN_ON_FALSE(bound_deinit, ESP_BOARD_ERR_DEVICE_NO_INIT, TAG, "No deinit function for device: %s", name);
    const esp_board_device_desc_t *desc = esp_board_find_device_desc(name);
    ESP_BOARD_RETURN_ON_DEVICE_NOT_FOUND(desc, name, TAG, "Device %s not found", name);

    /* Keep reverse lookup available to the callback. Once it returns the
     * handle may already have been freed, including on an error. */
    handle->ref_count = 0;
    esp_err_t ret = bound_deinit(handle->device_handle);
    handle->device_handle = NULL;
    if (ret != ESP_OK) {
        esp_board_runtime_mark_failed(name, ESP_BOARD_DRIVER_CLEANUP_FAILED);
        return ret;
    }
    return finish_device_cleanup(desc, desc->depends_on_num, owns_separate_power_ref(desc));
}

esp_err_t esp_board_device_deinit(const char *name)
{
    return esp_board_device_deinit_internal(name, false);
}

esp_err_t esp_board_device_show(const char *name)
{
    esp_err_t prepare_ret = ensure_board_prepared();
    ESP_BOARD_RETURN_ON_ERROR(prepare_ret, TAG, "Board prepare failed before device show");
    if (name) {
        /* Show information for specific device */
        const esp_board_device_desc_t *desc = esp_board_find_device_desc(name);
        ESP_BOARD_RETURN_ON_DEVICE_NOT_FOUND(desc, name, TAG, "Device %s not found", name);

        esp_board_device_handle_t *handle = esp_board_find_device_handle(name);
        ESP_LOGI(TAG, "Device %s:", name);
        ESP_LOGI(TAG, "  Type: %s", desc->type);
        ESP_LOGI(TAG, "  Config size: %d", desc->cfg_size);
        if (esp_board_runtime_get_failure(desc->name)) {
            ESP_LOGI(TAG, "  Status: Cleanup failed, restart required");
        } else if (handle) {
            ESP_LOGI(TAG, "  Handle: %p", handle->device_handle);
            ESP_LOGI(TAG, "  Status: %s", handle->device_handle ? "Initialized" : "Not initialized");
            ESP_LOGI(TAG, "  Ref count: %d", handle->ref_count);
        } else {
            ESP_LOGI(TAG, "  No handle found");
        }
    } else {
        /* Show information for all devices */
        const esp_board_device_desc_t *desc = g_esp_board_devices;
        while (desc && desc->name) {
            esp_board_device_handle_t *handle = esp_board_find_device_handle(desc->name);
            ESP_LOGI(TAG, "Device %s:", desc->name);
            ESP_LOGI(TAG, "  Type: %s", desc->type);
            ESP_LOGI(TAG, "  Config size: %d", desc->cfg_size);
            if (esp_board_runtime_get_failure(desc->name)) {
                ESP_LOGI(TAG, "  Status: Cleanup failed, restart required");
            } else if (handle) {
                ESP_LOGI(TAG, "  Handle: %p", handle->device_handle);
                ESP_LOGI(TAG, "  Status: %s", handle->device_handle ? "Initialized" : "Not initialized");
                ESP_LOGI(TAG, "  Ref count: %d", handle->ref_count);
            } else {
                ESP_LOGI(TAG, "  No handle found");
            }
            desc = desc->next;
        }
    }
    return ESP_OK;
}

esp_err_t esp_board_device_iterate_name_by_type(const char *type, void **cursor, const char **name)
{
    ESP_BOARD_RETURN_ON_FALSE(type && cursor && name, ESP_BOARD_ERR_DEVICE_INVALID_ARG, TAG, "Invalid args");
    esp_err_t prepare_ret = ensure_board_prepared();
    ESP_BOARD_RETURN_ON_ERROR(prepare_ret, TAG, "Board prepare failed before device iteration");

    const esp_board_device_desc_t *desc = (*cursor == NULL) ? g_esp_board_devices : ((const esp_board_device_desc_t *)(*cursor))->next;
    while (desc && desc->name) {
        if (desc->type && strcmp(desc->type, type) == 0) {
            *cursor = (void *)desc;
            *name = desc->name;
            return ESP_OK;
        }
        desc = desc->next;
    }

    *cursor = NULL;
    *name = NULL;
    return ESP_BOARD_ERR_DEVICE_NOT_FOUND;
}

esp_err_t esp_board_device_init_all(void)
{
    esp_err_t ret = esp_board_manager_prepare();
    ESP_BOARD_RETURN_ON_ERROR(ret, TAG, "Board prepare failed before device init_all");

    const esp_board_device_desc_t *desc = g_esp_board_devices;

    /* Initialize all devices in the list */
    while (desc && desc->name) {
        /* Check if device should be skipped during initialization */
        if (desc->init_skip) {
            ESP_LOGD(TAG, "Skipping initialization of device: %s (init_skip=true)", desc->name);
            desc = desc->next;
            continue;
        }

        ret = esp_board_device_init(desc->name);
        if (ret != ESP_OK) {
            ESP_LOGE(TAG, "Failed to initialize device: %s", desc->name);
        }
        desc = desc->next;
    }
    return ESP_OK;
}

esp_err_t esp_board_device_deinit_all(void)
{
    if (esp_board_runtime_get_prepare_state() == ESP_BOARD_RUNTIME_FAILED) {
        return ESP_ERR_INVALID_STATE;
    }

    esp_err_t result = ESP_OK;
    bool made_progress;
    do {
        made_progress = false;
        for (esp_board_device_handle_t *h = g_esp_board_device_handles; h; h = h->next) {
            if (h->ref_count == 0 || !h->device_handle || count_active_device_dependents(h->name) > 0) {
                continue;
            }
            esp_err_t ret = esp_board_device_deinit_internal(h->name, true);
            if (ret == ESP_OK) {
                made_progress = true;
            } else if (result == ESP_OK) {
                result = ret;
            }
        }
    } while (made_progress);

    for (esp_board_device_handle_t *h = g_esp_board_device_handles; h; h = h->next) {
        if (device_is_active(h->name)) {
            ESP_LOGW(TAG, "Device %s was not fully released", h->name);
            return result == ESP_OK ? ESP_FAIL : result;
        }
    }
    return result;
}

const esp_board_device_handle_t *esp_board_device_find_by_handle(void *device_handle)
{
    if (esp_board_runtime_get_prepare_state() == ESP_BOARD_RUNTIME_FAILED) {
        return NULL;
    }
    if (device_handle == NULL) {
        ESP_LOGE(TAG, "Device handle is NULL in find_device_by_handle");
        return NULL;
    }
    esp_board_device_handle_t *handle = g_esp_board_device_handles;
    esp_board_device_handle_t *slow = handle;
    esp_board_device_handle_t *fast = handle;
    while (handle) {
        if (handle->device_handle == device_handle && !esp_board_runtime_get_failure(handle->name)) {
            return handle;
        }
        handle = handle->next;
        slow = slow ? slow->next : NULL;
        fast = (fast && fast->next) ? fast->next->next : NULL;
        if (slow && slow == fast) {
            ESP_LOGE(TAG, "Device handle list contains a cycle");
            return NULL;
        }
    }
    return NULL;
}

static esp_err_t control_device_power(const char *name, bool power_on, bool acquire)
{
#if CONFIG_ESP_BOARD_DEV_POWER_CTRL_SUPPORT
    if (esp_board_runtime_get_prepare_state() == ESP_BOARD_RUNTIME_FAILED) {
        return ESP_ERR_INVALID_STATE;
    }
    if (name == NULL) {
        ESP_LOGE(TAG, "Device name is NULL");
        return ESP_BOARD_ERR_MANAGER_INVALID_ARG;
    }
    if (esp_board_runtime_get_failure(name)) {
        return ESP_ERR_INVALID_STATE;
    }
    /* Find the device description by name */
    const esp_board_device_desc_t *desc = esp_board_find_device_desc(name);
    ESP_BOARD_RETURN_ON_DEVICE_NOT_FOUND(desc, name, TAG, "Device %s not found", name);
    if (desc->power_ctrl_device == NULL) {
        ESP_LOGW(TAG, "Device %s has no power control device configured", name);
        return ESP_BOARD_ERR_DEVICE_NOT_SUPPORTED;
    }

    /* Each consumer retains its own reference even if the controller is already active. */
    esp_board_device_handle_t *handle = esp_board_find_device_handle(desc->power_ctrl_device);
    ESP_BOARD_RETURN_ON_DEVICE_NOT_FOUND(handle, desc->power_ctrl_device, TAG, "Power control device %s not found", desc->power_ctrl_device);
    bool acquired = false;
    if (acquire || handle->ref_count == 0) {
        esp_err_t ret = esp_board_device_init(desc->power_ctrl_device);
        if (ret != ESP_OK) {
            ESP_LOGE(TAG, "Failed to initialize power control device %s: %d", desc->power_ctrl_device, ret);
            return ret;
        }
        acquired = true;
    }
    if (handle->device_handle == NULL) {
        release_power_ctrl(desc, acquired);
        return ESP_BOARD_ERR_DEVICE_NO_HANDLE;
    }
    const esp_board_device_desc_t *power_ctrl_desc = esp_board_find_device_desc(desc->power_ctrl_device);
    if (power_ctrl_desc == NULL || power_ctrl_desc->sub_type == NULL) {
        ESP_LOGE(TAG, "Power control device %s has no sub_type", desc->power_ctrl_device);
        release_power_ctrl(desc, acquired);
        return power_ctrl_desc == NULL ? ESP_BOARD_ERR_DEVICE_NOT_FOUND : ESP_BOARD_ERR_MANAGER_INVALID_ARG;
    }

    /* Get the power control function by name */
    char power_ctrl_func_name[40];
    snprintf(power_ctrl_func_name, sizeof(power_ctrl_func_name), "%s_power_ctrl", power_ctrl_desc->sub_type);
    void *extra_func = NULL;
    if (esp_board_extra_func_get(power_ctrl_func_name, &extra_func) != 0) {
        ESP_LOGE(TAG, "Power control function %s not found for device %s", power_ctrl_func_name, desc->power_ctrl_device);
        release_power_ctrl(desc, acquired);
        return ESP_BOARD_ERR_MANAGER_INVALID_ARG;
    }
    esp_board_device_power_ctrl_func power_ctrl_func = (esp_board_device_power_ctrl_func)extra_func;

    /* The callback may itself request power. Reuse the reference just acquired. */
    if (acquire) {
        esp_board_runtime_set_power_state(name, ESP_BOARD_POWER_OFF);
    }
    if (power_ctrl_func(handle->device_handle, name, power_on) != 0) {
        ESP_LOGE(TAG, "Failed to control power for device %s", name);
        if (acquire) {
            esp_board_runtime_set_power_state(name, ESP_BOARD_POWER_UNBOUND);
        }
        release_power_ctrl(desc, acquired);
        return ESP_BOARD_ERR_MANAGER_INVALID_ARG;
    }

    return ESP_OK;
#else
    (void)name;
    (void)power_on;
    (void)acquire;
    ESP_LOGW(TAG, "Power control support not enabled in configuration");
    return ESP_BOARD_ERR_DEVICE_NOT_SUPPORTED;
#endif  /* CONFIG_ESP_BOARD_DEV_POWER_CTRL_SUPPORT */
}

esp_err_t esp_board_device_power_ctrl(const char *name, bool power_on)
{
    bool active = esp_board_runtime_is_initialized(name);
    bool acquire = active && esp_board_runtime_get_power_state(name) == ESP_BOARD_POWER_UNBOUND;
    esp_err_t ret = control_device_power(name, power_on, acquire);
    if (ret == ESP_OK && active) {
        esp_board_runtime_set_power_state(name, power_on ? ESP_BOARD_POWER_ON : ESP_BOARD_POWER_OFF);
    }
    return ret;
}

esp_err_t esp_board_device_callback_register(const char *name, void *call_back_func, void *user_data)
{
    ESP_BOARD_RETURN_ON_FALSE(name && call_back_func, ESP_BOARD_ERR_DEVICE_INVALID_ARG, TAG, "Invalid arguments");
    esp_err_t err = ensure_board_prepared();
    ESP_BOARD_RETURN_ON_ERROR(err, TAG, "Board prepare failed before callback registration");

    /* Find device descriptor */
    const esp_board_device_desc_t *dev_desc = esp_board_find_device_desc(name);
    ESP_BOARD_RETURN_ON_FALSE(dev_desc, ESP_BOARD_ERR_DEVICE_NOT_FOUND, TAG, "Device %s not found", name);

    /* Get device-specific callback registration function */
    void *extra_func = NULL;
    err = esp_board_extra_func_get(dev_desc->type, &extra_func);
    if (err != 0) {
        ESP_LOGE(TAG, "Callback register func for device type %s not found", dev_desc->type);
        return ESP_BOARD_ERR_DEVICE_NOT_SUPPORTED;
    }

    /* Get device handle */
    void *dev_handle = NULL;
    err = esp_board_device_get_handle(name, &dev_handle);
    if (err != ESP_OK) {
        ESP_LOGE(TAG, "Failed to get device handle for %s", name);
        return ESP_BOARD_ERR_DEVICE_NOT_FOUND;
    }

    /* Cast to appropriate function pointer type and call */
    esp_board_device_callback_register_func register_func = (esp_board_device_callback_register_func)extra_func;
    void *cfg = NULL;
    uint16_t cfg_size = 0;
    err = esp_board_runtime_lock();
    ESP_BOARD_RETURN_ON_ERROR(err, TAG, "Failed to lock runtime for callback config lookup");
    resolve_effective_config(name, dev_desc, &cfg, &cfg_size);
    esp_board_runtime_unlock();

    err = register_func(dev_handle, cfg, cfg_size, call_back_func, user_data);
    if (err != 0) {
        ESP_LOGE(TAG, "Device callback registration failed for %s, ", name);
        return ESP_BOARD_ERR_DEVICE_INIT_FAILED;
    }

    ESP_LOGI(TAG, "Callback registered for device %s", name);
    return ESP_OK;
}
