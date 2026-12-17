/*
 * SPDX-FileCopyrightText: 2025 Espressif Systems (Shanghai) CO., LTD
 * SPDX-License-Identifier: LicenseRef-Espressif-Modified-MIT
 *
 * See LICENSE file for details.
 */

#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>
#include "driver/i2s_common.h"
#include "esp_log.h"
#if defined(__has_include)
#if __has_include("hal/i2s_periph.h")
#include "hal/i2s_periph.h"
#elif __has_include("soc/i2s_periph.h")
#include "soc/i2s_periph.h"
#else
#error "Missing I2S peripheral signal header: expected hal/i2s_periph.h or soc/i2s_periph.h"
#endif  /* __has_include("hal/i2s_periph.h") */
#else
#include "soc/i2s_periph.h"
#endif  /* defined(__has_include) */
#include "esp_board_manager_err.h"
#include "periph_i2s.h"

#if (ESP_IDF_VERSION >= ESP_IDF_VERSION_VAL(6, 0, 0)) ||                                                    \
    (ESP_IDF_VERSION >= ESP_IDF_VERSION_VAL(5, 5, 3) && ESP_IDF_VERSION < ESP_IDF_VERSION_VAL(5, 6, 0)) ||  \
    (ESP_IDF_VERSION >= ESP_IDF_VERSION_VAL(5, 4, 4) && ESP_IDF_VERSION < ESP_IDF_VERSION_VAL(5, 5, 0))
#define PERIPH_I2S_HAS_CHAN_INFO_IS_ENABLED  1
#else
#define PERIPH_I2S_HAS_CHAN_INFO_IS_ENABLED  0
#endif  /* (ESP_IDF_VERSION >= ESP_IDF_VERSION_VAL(6, 0, 0)) ||                                                    \ */

typedef struct {
    i2s_chan_handle_t  chan_in;        /*!< I2S input channel handle */
    i2s_chan_handle_t  chan_out;       /*!< I2S output channel handle */
    bool               in_en;          /*!< RX enabled */
    bool               out_en;         /*!< TX enabled */
    uint8_t            in_owned  : 1;  /*!< RX handle returned to a consumer */
    uint8_t            out_owned : 1;  /*!< TX handle returned to a consumer */
    uint8_t            failed    : 1;  /*!< Failed cleanup blocks both directions on this port until restart */
} periph_i2s_chan_t;

static const char *TAG = "PERIPH_I2S";
static periph_i2s_chan_t i2s_chan_handles[SOC_I2S_NUM] = {0};

static esp_err_t periph_i2s_disable_channel(i2s_chan_handle_t handle, bool *enabled, const char *label)
{
    esp_err_t ret;
#if PERIPH_I2S_HAS_CHAN_INFO_IS_ENABLED
    i2s_chan_info_t chan_info;
    ret = i2s_channel_get_info(handle, &chan_info);
    if (ret == ESP_ERR_NOT_FOUND) {
        ESP_LOGW(TAG, "I2S %s channel is no longer registered", label);
        return ret;
    }
    if (ret == ESP_OK) {
        *enabled = chan_info.is_enabled;
    } else {
        ESP_LOGW(TAG, "Failed to get I2S %s channel info: %s", label, esp_err_to_name(ret));
    }
#endif  /* PERIPH_I2S_HAS_CHAN_INFO_IS_ENABLED */
    if (!*enabled) {
        return ESP_OK;
    }
    ret = i2s_channel_disable(handle);
    if (ret == ESP_OK) {
        *enabled = false;
    } else {
        ESP_LOGW(TAG, "Failed to disable I2S %s channel: %s", label, esp_err_to_name(ret));
    }
    return ret;
}

static esp_err_t periph_i2s_delete_channel(i2s_chan_handle_t *handle, bool *enabled, const char *label)
{
    esp_err_t ret = i2s_del_channel(*handle);
    if (ret == ESP_OK) {
        *handle = NULL;
        *enabled = false;
    } else {
        if (ret == ESP_ERR_INVALID_STATE) {
            *enabled = true;
        }
        ESP_LOGW(TAG, "Failed to delete I2S %s channel: %s", label, esp_err_to_name(ret));
    }
    return ret;
}

static esp_err_t periph_i2s_release_channel(i2s_chan_handle_t *handle, bool *enabled, const char *label)
{
    if (*handle == NULL) {
        return ESP_OK;
    }
    if (periph_i2s_disable_channel(*handle, enabled, label) == ESP_ERR_NOT_FOUND) {
        *handle = NULL;
        *enabled = false;
        return ESP_OK;
    }
    return periph_i2s_delete_channel(handle, enabled, label);
}

static void periph_i2s_rollback_init(periph_i2s_chan_t *slot, bool keep_tx, void **periph_handle)
{
    if ((!slot->in_owned && periph_i2s_release_channel(&slot->chan_in, &slot->in_en, "RX") != ESP_OK) ||
        (!keep_tx && periph_i2s_release_channel(&slot->chan_out, &slot->out_en, "TX") != ESP_OK)) {
        /* Retain the port without publishing a channel owned by another consumer. */
        slot->failed = true;
        *periph_handle = slot;
    }
}

esp_err_t periph_i2s_get_data_out_signal(const char *name, int line, int *sig_idx)
{
    if (name == NULL || name[0] == '\0' || sig_idx == NULL || line < 0) {
        return ESP_ERR_INVALID_ARG;
    }

    periph_i2s_config_t *i2s_cfg = NULL;
    esp_err_t ret = esp_board_periph_get_config(name, (void **)&i2s_cfg);
    if (ret != ESP_OK || i2s_cfg == NULL) {
        ESP_LOGE(TAG, "Get I2S peripheral config failed, name:%s err:%s", name, esp_err_to_name(ret));
        if (ret == ESP_BOARD_ERR_PERIPH_NOT_FOUND) {
            return ESP_ERR_NOT_FOUND;
        }
        if (ret == ESP_BOARD_ERR_PERIPH_NOT_SUPPORTED) {
            return ESP_ERR_NOT_SUPPORTED;
        }
        return ESP_ERR_INVALID_ARG;
    }

    int port = i2s_cfg->port;
    if (port < 0 || port >= SOC_I2S_NUM) {
        ESP_LOGE(TAG, "I2S peripheral '%s' has invalid port: %d", name, port);
        return ESP_ERR_INVALID_ARG;
    }

    int signal = -1;
    const i2s_signal_conn_t *sig_conn = &i2s_periph_signal[port];

    if (line == 0) {
#if SOC_I2S_PDM_MAX_TX_LINES > 0
        signal = sig_conn->data_out_sigs[0];
#else
        signal = sig_conn->data_out_sig;
#endif  /* SOC_I2S_PDM_MAX_TX_LINES > 0 */
    } else {
#if SOC_I2S_PDM_MAX_TX_LINES > 1
        if (line >= SOC_I2S_PDM_MAX_TX_LINES) {
            return ESP_ERR_NOT_SUPPORTED;
        }
        signal = sig_conn->data_out_sigs[line];
#else
        return ESP_ERR_NOT_SUPPORTED;
#endif  /* SOC_I2S_PDM_MAX_TX_LINES > 1 */
    }

    /* Unsupported lines may be encoded as 0xFF (from uint8_t -1), and on some targets
     * (e.g. esp32h2) line>0 can resolve to 0 when only data_out_sig is initialized. */
    if (signal < 0 || signal == 0xFF || (line > 0 && signal == 0)) {
        return ESP_ERR_NOT_SUPPORTED;
    }
    *sig_idx = signal;
    return ESP_OK;
}

int periph_i2s_init(void *cfg, int cfg_size, void **periph_handle)
{
    if (!cfg || !periph_handle || cfg_size < (int)sizeof(periph_i2s_config_t)) {
        ESP_LOGE(TAG, "Invalid parameters");
        return -1;
    }
    periph_i2s_config_t *config = (periph_i2s_config_t *)cfg;
    if (config->port < 0 || config->port >= SOC_I2S_NUM) {
        ESP_LOGE(TAG, "Port number is invalid, %d", config->port);
        return -1;
    }
    if (config->direction != I2S_DIR_TX && config->direction != I2S_DIR_RX) {
        ESP_LOGE(TAG, "I2S[%d] Invalid direction: %d", config->port, config->direction);
        return -1;
    }

    esp_err_t err = ESP_OK;
    i2s_chan_config_t chan_cfg = I2S_CHANNEL_DEFAULT_CONFIG(config->port, config->role);
    chan_cfg.auto_clear = true;
    periph_i2s_chan_t *slot = &i2s_chan_handles[config->port];
    if (slot->failed) {
        ESP_LOGE(TAG, "I2S[%d] cleanup previously failed; restart required", config->port);
        return -1;
    }
    /* An existing RX consumer may need an unowned TX channel for its clock. */
    bool keep_tx = slot->out_owned || (slot->in_owned && slot->out_en);

    if (config->mode == I2S_COMM_MODE_PDM) {
        if (config->direction == I2S_DIR_RX && slot->chan_in == NULL) {
            err = i2s_new_channel(&chan_cfg, NULL, &slot->chan_in);
        } else if (config->direction == I2S_DIR_TX && slot->chan_out == NULL) {
            err = i2s_new_channel(&chan_cfg, &slot->chan_out, NULL);
        }
    } else if (slot->chan_out == NULL && slot->chan_in == NULL) {
        /**
         * STD/TDM duplex boards clock RX from TX. Allocate both channels on the
         * first init of an empty port. PDM RX stays RX-only above.
         */
        err = i2s_new_channel(&chan_cfg, &slot->chan_out, &slot->chan_in);
    } else if (config->direction == I2S_DIR_RX && slot->chan_in == NULL) {
        err = i2s_new_channel(&chan_cfg, NULL, &slot->chan_in);
    } else if (config->direction == I2S_DIR_TX && slot->chan_out == NULL) {
        err = i2s_new_channel(&chan_cfg, &slot->chan_out, NULL);
    }
    if (err != ESP_OK) {
        periph_i2s_rollback_init(slot, keep_tx, periph_handle);
        ESP_LOGE(TAG, "I2S[%d] new channel failed: %s", config->port, esp_err_to_name(err));
        return -1;
    }

    if (config->mode == I2S_COMM_MODE_STD) {
        if (config->direction == I2S_DIR_TX && !slot->out_en) {
            err = i2s_channel_init_std_mode(slot->chan_out, &config->i2s_cfg.std);
            if (err != ESP_OK) {
                goto fail;
            }
            err = i2s_channel_enable(slot->chan_out);
            if (err != ESP_OK) {
                goto fail;
            }
            slot->out_en = true;
        } else if (config->direction == I2S_DIR_RX && !slot->in_en) {
            /* TX enabled here is a clock helper only; do not mark out_owned. */
            if (slot->out_en == false) {
                err = i2s_channel_init_std_mode(slot->chan_out, &config->i2s_cfg.std);
                if (err != ESP_OK) {
                    goto fail;
                }
                err = i2s_channel_enable(slot->chan_out);
                if (err != ESP_OK) {
                    goto fail;
                }
                slot->out_en = true;
            }
            err = i2s_channel_init_std_mode(slot->chan_in, &config->i2s_cfg.std);
            if (err != ESP_OK) {
                goto fail;
            }
            err = i2s_channel_enable(slot->chan_in);
            if (err != ESP_OK) {
                goto fail;
            }
            slot->in_en = true;
        } else {
            ESP_LOGW(TAG, "I2S[%d] STD already enabled, tx:%p, rx:%p", config->port, slot->chan_out, slot->chan_in);
        }
        ESP_LOGI(TAG, "I2S[%d] STD, %s, ws: %d, bclk: %d, dout: %d, din: %d", config->port,
                 config->direction == I2S_DIR_TX ? " TX" : "RX", config->i2s_cfg.std.gpio_cfg.ws, config->i2s_cfg.std.gpio_cfg.bclk,
                 config->i2s_cfg.std.gpio_cfg.dout, config->i2s_cfg.std.gpio_cfg.din);
    }
#if CONFIG_SOC_I2S_SUPPORTS_TDM
    else if (config->mode == I2S_COMM_MODE_TDM) {
        if (config->direction == I2S_DIR_TX && !slot->out_en) {
            err = i2s_channel_init_tdm_mode(slot->chan_out, &config->i2s_cfg.tdm);
            if (err != ESP_OK) {
                goto fail;
            }
            err = i2s_channel_enable(slot->chan_out);
            if (err != ESP_OK) {
                goto fail;
            }
            slot->out_en = true;
        } else if (config->direction == I2S_DIR_RX && !slot->in_en) {
            /* TX enabled here is a clock helper only; do not mark out_owned. */
            if (slot->out_en == false) {
                err = i2s_channel_init_tdm_mode(slot->chan_out, &config->i2s_cfg.tdm);
                if (err != ESP_OK) {
                    goto fail;
                }
                err = i2s_channel_enable(slot->chan_out);
                if (err != ESP_OK) {
                    goto fail;
                }
                slot->out_en = true;
            }
            err = i2s_channel_init_tdm_mode(slot->chan_in, &config->i2s_cfg.tdm);
            if (err != ESP_OK) {
                goto fail;
            }
            err = i2s_channel_enable(slot->chan_in);
            if (err != ESP_OK) {
                goto fail;
            }
            slot->in_en = true;
        } else {
            ESP_LOGW(TAG, "I2S[%d] TDM already enabled, tx:%p, rx:%p", config->port, slot->chan_out, slot->chan_in);
        }
        ESP_LOGI(TAG, "I2S[%d] TDM, %s, ws: %d, bclk: %d, dout: %d, din: %d", config->port,
                 config->direction == I2S_DIR_TX ? " TX" : "RX", config->i2s_cfg.tdm.gpio_cfg.ws, config->i2s_cfg.tdm.gpio_cfg.bclk,
                 config->i2s_cfg.tdm.gpio_cfg.dout, config->i2s_cfg.tdm.gpio_cfg.din);
    }
#endif  // CONFIG_SOC_I2S_SUPPORTS_TDM
#if CONFIG_SOC_I2S_SUPPORTS_PDM
    else if (config->mode == I2S_COMM_MODE_PDM) {
        if (config->direction == I2S_DIR_TX && !slot->out_en) {
#if CONFIG_SOC_I2S_SUPPORTS_PDM_TX
            err = i2s_channel_init_pdm_tx_mode(slot->chan_out, &config->i2s_cfg.pdm_tx);
            if (err != ESP_OK) {
                goto fail;
            }
            err = i2s_channel_enable(slot->chan_out);
            if (err != ESP_OK) {
                goto fail;
            }
            slot->out_en = true;
            ESP_LOGI(TAG, "I2S[%d] PDM-TX, clk: %d, dout: %d", config->port, config->i2s_cfg.pdm_tx.gpio_cfg.clk, config->i2s_cfg.pdm_tx.gpio_cfg.dout);
#endif  // CONFIG_SOC_I2S_SUPPORTS_PDM_TX
        } else if (config->direction == I2S_DIR_RX && !slot->in_en) {
#if CONFIG_SOC_I2S_SUPPORTS_PDM_RX
            err = i2s_channel_init_pdm_rx_mode(slot->chan_in, &config->i2s_cfg.pdm_rx);
            if (err != ESP_OK) {
                goto fail;
            }
            err = i2s_channel_enable(slot->chan_in);
            if (err != ESP_OK) {
                goto fail;
            }
            slot->in_en = true;
            ESP_LOGI(TAG, "I2S[%d] PDM-RX, clk: %d, din: %d", config->port, config->i2s_cfg.pdm_rx.gpio_cfg.clk, config->i2s_cfg.pdm_rx.gpio_cfg.din);
#endif  // CONFIG_SOC_I2S_SUPPORTS_PDM_RX
        } else {
            ESP_LOGW(TAG, "I2S[%d] PDM already enabled, tx:%p, rx:%p", config->port, slot->chan_out, slot->chan_in);
        }
    }
#endif  // CONFIG_SOC_I2S_SUPPORTS_PDM
    else {
        ESP_LOGE(TAG, "I2S[%d] Invalid mode: %d", config->port, config->mode);
        err = ESP_ERR_INVALID_ARG;
        goto fail;
    }

    if (config->direction == I2S_DIR_TX) {
        slot->out_owned = true;
        *periph_handle = slot->chan_out;
    } else {
        slot->in_owned = true;
        *periph_handle = slot->chan_in;
    }
    ESP_LOGI(TAG, "I2S[%d] initialize success: %p", config->port, *periph_handle);
    return 0;

fail:
    periph_i2s_rollback_init(slot, keep_tx, periph_handle);
    ESP_LOGE(TAG, "I2S[%d] initialize failed: %s", config->port, esp_err_to_name(err));
    return -1;
}

static esp_err_t periph_i2s_release_rx(periph_i2s_chan_t *slot)
{
    if (slot->out_owned || slot->chan_out == NULL) {
        return periph_i2s_release_channel(&slot->chan_in, &slot->in_en, "RX");
    }

    /* Stop RX before releasing its clock helper. INVALID_STATE means RX is already stopped. */
    esp_err_t stopped = periph_i2s_disable_channel(slot->chan_in, &slot->in_en, "RX");
    if (stopped != ESP_OK && stopped != ESP_ERR_INVALID_STATE && stopped != ESP_ERR_NOT_FOUND) {
        return stopped;
    }
    slot->in_en = false;
    esp_err_t ret = periph_i2s_release_channel(&slot->chan_out, &slot->out_en, "TX");
    if (ret != ESP_OK) {
        return ret;
    }
    if (stopped == ESP_ERR_NOT_FOUND) {
        slot->chan_in = NULL;
        return ESP_OK;
    }
    return periph_i2s_delete_channel(&slot->chan_in, &slot->in_en, "RX");
}

int periph_i2s_deinit(void *periph_handle)
{
    if (!periph_handle) {
        ESP_LOGE(TAG, "Invalid handle");
        return -1;
    }
    i2s_chan_handle_t handle = (i2s_chan_handle_t)periph_handle;
    for (size_t i = 0; i < SOC_I2S_NUM; i++) {
        periph_i2s_chan_t *slot = &i2s_chan_handles[i];

        if (slot->chan_out == handle) {
            if (!slot->out_owned) {
                ESP_LOGW(TAG, "I2S[%u] TX handle is not owned", (unsigned)i);
                return -1;
            }
            if (slot->failed) {
                return -1;
            }
            if (!slot->in_owned &&
                (periph_i2s_release_channel(&slot->chan_in, &slot->in_en, "RX") != ESP_OK ||
                 periph_i2s_release_channel(&slot->chan_out, &slot->out_en, "TX") != ESP_OK)) {
                slot->failed = true;
                return -1;
            }
            /* Keep the TX clock available while another consumer owns RX. */
            slot->out_owned = false;
            return 0;
        }
        if (slot->chan_in == handle) {
            if (!slot->in_owned) {
                ESP_LOGW(TAG, "I2S[%u] RX handle is not owned", (unsigned)i);
                return -1;
            }
            if (slot->failed || periph_i2s_release_rx(slot) != ESP_OK) {
                slot->failed = true;
                return -1;
            }
            slot->in_owned = false;
            return 0;
        }
    }
    ESP_LOGE(TAG, "I2S handle not found: %p", periph_handle);
    return -1;
}
