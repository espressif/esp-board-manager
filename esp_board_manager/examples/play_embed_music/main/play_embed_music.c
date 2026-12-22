/*
 * SPDX-FileCopyrightText: 2026 Espressif Systems (Shanghai) CO., LTD
 *
 * SPDX-License-Identifier: Apache-2.0
 */

#include <inttypes.h>
#include <stdbool.h>
#include <stdlib.h>
#include <string.h>
#include "esp_err.h"
#include "esp_log.h"
#include "esp_board_manager_includes.h"

static const char *TAG = "BMGR_EMBED_MUSIC";

#define DEFAULT_PLAY_VOL  60

// Embedded audio file
extern const uint8_t test_wav_start[] asm("_binary_test_wav_start");
extern const uint8_t test_wav_end[] asm("_binary_test_wav_end");

void app_main(void)
{
    ESP_LOGI(TAG, "Playing embedded music");
    esp_err_t ret = ESP_OK;
    void *handle = NULL;
    bool playback_completed = false;
    const size_t buffer_size = 5 * 1024;
    uint8_t *playback_buf = NULL;

    // Initialize audio DAC device
    ret = esp_board_manager_init_device_by_name(ESP_BOARD_DEVICE_NAME_AUDIO_DAC);
    if (ret != ESP_OK) {
        ESP_LOGE(TAG, "Failed to initialize audio DAC device");
        return;
    }

    // Get DAC device handle
    ret = esp_board_manager_get_device_handle(ESP_BOARD_DEVICE_NAME_AUDIO_DAC, &handle);
    if (ret != ESP_OK || handle == NULL) {
        ESP_LOGE(TAG, "Failed to get DAC device handle");
        goto cleanup;
    }
    dev_audio_codec_handles_t *dac_handle = handle;

    // Calculate embedded file size
    size_t embedded_file_size = test_wav_end - test_wav_start;
    ESP_LOGI(TAG, "Embedded WAV file size: %zu bytes", embedded_file_size);

    // The bundled PCM WAV has a 44-byte header followed by audio samples.
    const uint8_t *current_pos = test_wav_start;
    if (embedded_file_size <= 44) {
        ESP_LOGE(TAG, "Embedded WAV file has no audio data");
        goto cleanup;
    }

    // Parse WAV header manually
    uint32_t sample_rate;
    uint16_t channels;
    uint16_t bits_per_sample;
    memcpy(&sample_rate, current_pos + 24, sizeof(sample_rate));
    memcpy(&channels, current_pos + 22, sizeof(channels));
    memcpy(&bits_per_sample, current_pos + 34, sizeof(bits_per_sample));
    ESP_LOGI(TAG, "WAV file info: %" PRIu32 " Hz, %d channel%s, %d bits",
             sample_rate, channels, channels == 1 ? "" : "s", bits_per_sample);

    // Configure DAC
    esp_codec_dev_sample_info_t fs = {
        .sample_rate = sample_rate,
        .channel = channels,
        .bits_per_sample = bits_per_sample,
    };
    ret = esp_codec_dev_open(dac_handle->codec_dev, &fs);
    if (ret != ESP_CODEC_DEV_OK) {
        ESP_LOGE(TAG, "Failed to open codec device");
        goto cleanup;
    }

    // Set output volume
    ret = esp_codec_dev_set_out_vol(dac_handle->codec_dev, DEFAULT_PLAY_VOL);
    if (ret != ESP_CODEC_DEV_OK) {
        ESP_LOGW(TAG, "Failed to set DAC volume");
        // Continue playback anyway
    }

    playback_buf = (uint8_t *)malloc(buffer_size);
    if (playback_buf == NULL) {
        ESP_LOGE(TAG, "Failed to allocate playback buffer");
        goto cleanup;
    }

    // Skip WAV header (44 bytes) and play audio data
    current_pos += 44;
    size_t audio_data_size = embedded_file_size - 44;
    size_t remaining_data = audio_data_size;
    while (remaining_data > 0) {
        size_t bytes_to_write = (remaining_data > buffer_size) ? buffer_size : remaining_data;
        memcpy(playback_buf, current_pos, bytes_to_write);
        ret = esp_codec_dev_write(dac_handle->codec_dev, playback_buf, bytes_to_write);
        if (ret != ESP_CODEC_DEV_OK) {
            ESP_LOGE(TAG, "Failed to write to DAC");
            goto cleanup;
        }
        current_pos += bytes_to_write;
        remaining_data -= bytes_to_write;
    }

    playback_completed = true;

cleanup:
    free(playback_buf);
    // Deinitialize audio DAC device
    ret = esp_board_manager_deinit_device_by_name(ESP_BOARD_DEVICE_NAME_AUDIO_DAC);
    if (ret != ESP_OK) {
        ESP_LOGE(TAG, "Failed to deinitialize audio DAC device");
    } else if (playback_completed) {
        ESP_LOGI(TAG, "Embedded WAV file playback completed");
    }
}
