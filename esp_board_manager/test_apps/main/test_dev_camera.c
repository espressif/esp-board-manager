/*
 * SPDX-FileCopyrightText: 2025 Espressif Systems (Shanghai) CO., LTD
 * SPDX-License-Identifier: LicenseRef-Espressif-Modified-MIT
 *
 * See LICENSE file for details.
 */

#include <fcntl.h>
#include <linux/videodev2.h>
#include <stdbool.h>
#include <stdio.h>
#include <string.h>
#include <sys/ioctl.h>
#include <sys/mman.h>
#include <unistd.h>
#include "esp_err.h"
#include "esp_heap_caps.h"
#include "esp_log.h"
#include "esp_timer.h"
#include "dev_camera.h"
#include "esp_board_device.h"
#include "esp_board_manager.h"
#include "esp_board_manager_defs.h"
#include "esp_jpeg_enc.h"
#include "bmgr_test_names.h"
#include "test_dev_camera.h"
#include "test_dev_camera_convert.h"

#define BUFFER_COUNT     2
#define CAPTURE_SECONDS  3
#define MEMORY_TYPE      V4L2_MEMORY_MMAP

static const char *TAG = "TEST_DEV_CAMERA";

static esp_err_t camera_capture_stream_by_format(int fd, int type, uint32_t v4l2_format, uint32_t width, uint32_t height)
{
    uint8_t *buffer[BUFFER_COUNT];
    uint32_t frame_size;
    uint32_t frame_count;
    struct v4l2_buffer buf;
    struct v4l2_requestbuffers req;
    struct v4l2_format format = {
        .type = type,
        .fmt.pix.width = width,
        .fmt.pix.height = height,
        .fmt.pix.pixelformat = v4l2_format,
    };

    if (ioctl(fd, VIDIOC_S_FMT, &format) != 0) {
        return ESP_FAIL;
    }

    memset(&req, 0, sizeof(req));
    req.count = BUFFER_COUNT;
    req.type = type;
    req.memory = MEMORY_TYPE;
    if (ioctl(fd, VIDIOC_REQBUFS, &req) != 0) {
        ESP_LOGE(TAG, "failed to require buffer");
        return ESP_FAIL;
    }

    for (int i = 0; i < BUFFER_COUNT; i++) {
        memset(&buf, 0, sizeof(buf));
        buf.type = type;
        buf.memory = MEMORY_TYPE;
        buf.index = i;
        if (ioctl(fd, VIDIOC_QUERYBUF, &buf) != 0) {
            ESP_LOGE(TAG, "failed to query buffer");
            return ESP_FAIL;
        }

        buffer[i] = (uint8_t *)mmap(NULL, buf.length, PROT_READ | PROT_WRITE,
                                    MAP_SHARED, fd, buf.m.offset);

        if (!buffer[i]) {
            ESP_LOGE(TAG, "failed to map buffer");
            return ESP_FAIL;
        }

        if (ioctl(fd, VIDIOC_QBUF, &buf) != 0) {
            ESP_LOGE(TAG, "failed to queue video frame");
            return ESP_FAIL;
        }
    }

    if (ioctl(fd, VIDIOC_STREAMON, &type) != 0) {
        ESP_LOGE(TAG, "failed to start stream");
        return ESP_FAIL;
    }

    frame_count = 0;
    frame_size = 0;
    int64_t start_time_us = esp_timer_get_time();
    bool frame_held = false;
    while (1) {
        memset(&buf, 0, sizeof(buf));
        buf.type = type;
        buf.memory = MEMORY_TYPE;
        if (ioctl(fd, VIDIOC_DQBUF, &buf) != 0) {
            ESP_LOGE(TAG, "failed to receive video frame");
            return ESP_FAIL;
        }
        /**
         * If no error, the flags has V4L2_BUF_FLAG_DONE. If error, the flags has V4L2_BUF_FLAG_ERROR.
         * We need to skip these frames, but we also need queue the buffer.
         */
        bool valid_frame = (buf.flags & V4L2_BUF_FLAG_DONE) && !(buf.flags & V4L2_BUF_FLAG_ERROR) && buf.index < BUFFER_COUNT && buf.bytesused > 0;
        if (valid_frame) {
            frame_size += buf.bytesused;
            frame_count++;
        }

        if (esp_timer_get_time() - start_time_us >= (CAPTURE_SECONDS * 1000 * 1000)) {
            /* Keep the final completed frame out of the driver's queue while saving it. */
            frame_held = valid_frame;
            break;
        }

        if (ioctl(fd, VIDIOC_QBUF, &buf) != 0) {
            ESP_LOGE(TAG, "failed to queue video frame");
            return ESP_FAIL;
        }
    }

    if (ioctl(fd, VIDIOC_STREAMOFF, &type) != 0) {
        ESP_LOGE(TAG, "failed to stop stream");
        return ESP_FAIL;
    }

    if (!frame_held) {
        ESP_LOGE(TAG, "No completed frame available for saving");
        return ESP_FAIL;
    }

    if (frame_count > 0) {
        ESP_LOGI(TAG, "\twidth:  %" PRIu32, format.fmt.pix.width);
        ESP_LOGI(TAG, "\theight: %" PRIu32, format.fmt.pix.height);
        ESP_LOGI(TAG, "\tsize:   %" PRIu32, frame_size / frame_count);
        ESP_LOGI(TAG, "\tFPS:    %" PRIu32, frame_count / CAPTURE_SECONDS);
    } else {
        ESP_LOGW(TAG, "No frame captured");
    }

    ESP_LOGI(TAG, "Held frame: index=%" PRIu32 " bytes=%" PRIu32 " flags=0x%" PRIx32,
             buf.index, buf.bytesused, buf.flags);

#ifdef CONFIG_ESP_BOARD_DEV_FS_FAT_SUPPORT
    ESP_LOGI(TAG, "Save JPEG file to sd card...");
    jpeg_enc_config_t jpeg_enc_cfg = DEFAULT_JPEG_ENC_CONFIG();
    jpeg_enc_cfg.width = format.fmt.pix.width;
    jpeg_enc_cfg.height = format.fmt.pix.height;
    int input_src_size = 0;
    uint8_t *jpeg_input_buf = buffer[buf.index];
    uint8_t *converted_buf = NULL;
    size_t converted_len = 0;
    switch (format.fmt.pix.pixelformat) {
        case V4L2_PIX_FMT_SBGGR8:
        case V4L2_PIX_FMT_GREY:
            jpeg_enc_cfg.src_type = JPEG_PIXEL_FORMAT_GRAY;
            jpeg_enc_cfg.subsampling = JPEG_SUBSAMPLE_GRAY;
            input_src_size = format.fmt.pix.width * format.fmt.pix.height;
            break;
        case V4L2_PIX_FMT_YUV422P:
            jpeg_enc_cfg.src_type = JPEG_PIXEL_FORMAT_YCbYCr;
            jpeg_enc_cfg.subsampling = JPEG_SUBSAMPLE_422;
            input_src_size = format.fmt.pix.width * format.fmt.pix.height * 2;
            break;
        case V4L2_PIX_FMT_RGB565:
            jpeg_enc_cfg.src_type = JPEG_PIXEL_FORMAT_RGB565_LE;
            jpeg_enc_cfg.subsampling = JPEG_SUBSAMPLE_420;
            input_src_size = format.fmt.pix.width * format.fmt.pix.height * 2;
            break;
        case V4L2_PIX_FMT_RGB565X:
            jpeg_enc_cfg.src_type = JPEG_PIXEL_FORMAT_RGB565_BE;
            jpeg_enc_cfg.subsampling = JPEG_SUBSAMPLE_420;
            input_src_size = format.fmt.pix.width * format.fmt.pix.height * 2;
            ESP_LOGI(TAG, "JPEG input: native RGB565_BE (no IMGFX conversion)");
            break;
        default: {
            /* esp_jpeg_enc has no native src_type for this camera format (e.g. packed
             * YUYV/UYVY); convert it to RGB565 via ESP-IMGFX first instead of failing
             * outright, the same conversion the camera.lcd preview case uses. */
            esp_err_t conv_ret = camera_convert_to_rgb565(format.fmt.pix.pixelformat,
                                                          format.fmt.pix.width, format.fmt.pix.height,
                                                          format.fmt.pix.bytesperline,
                                                          buffer[buf.index], buf.bytesused,
                                                          &converted_buf, &converted_len);
            if (conv_ret != ESP_OK) {
                char fourcc[5];
                ESP_LOGE(TAG, "Unsupported format: %s (%s)",
                         camera_convert_fourcc_to_str(format.fmt.pix.pixelformat, fourcc),
                         esp_err_to_name(conv_ret));
                return ESP_ERR_NOT_SUPPORTED;
            }
            jpeg_enc_cfg.src_type = JPEG_PIXEL_FORMAT_RGB565_LE;
            jpeg_enc_cfg.subsampling = JPEG_SUBSAMPLE_420;
            input_src_size = (int)converted_len;
            jpeg_input_buf = converted_buf;
            break;
        }
    }

    jpeg_enc_handle_t jpeg_enc = NULL;

    if (jpeg_enc_open(&jpeg_enc_cfg, &jpeg_enc) != JPEG_ERR_OK) {
        ESP_LOGE(TAG, "Jpeg encoder open failed");
        if (converted_buf != NULL) {
            heap_caps_free(converted_buf);
        }
        return ESP_FAIL;
    }

    int calc_size = jpeg_enc_cfg.width * jpeg_enc_cfg.height * 3 / 8;
    int outbuf_size = (calc_size > (50 * 1024)) ? calc_size : (50 * 1024);
    int out_len = 0;
    esp_err_t save_ret = ESP_FAIL;
    uint8_t *outbuf = NULL;
    outbuf = (uint8_t *)calloc(1, outbuf_size);
    if (outbuf == NULL) {
        ESP_LOGE(TAG, "Failed to allocate output buffer");
        goto jpeg_enc_exit;
    }

    if (jpeg_enc_process(jpeg_enc, jpeg_input_buf, input_src_size, outbuf, outbuf_size, &out_len) != JPEG_ERR_OK) {
        ESP_LOGE(TAG, "Jpeg encoder process failed");
        goto jpeg_enc_exit;
    }

    char output_path[96];
    char fourcc[5];
    snprintf(output_path, sizeof(output_path), "/sdcard/capture_%" PRIu32 "x%" PRIu32 "_%s.jpg",
             format.fmt.pix.width, format.fmt.pix.height,
             camera_convert_fourcc_to_str(format.fmt.pix.pixelformat, fourcc));
    FILE *out = fopen(output_path, "wb");
    if (out == NULL) {
        ESP_LOGE(TAG, "Failed to open output file");
        goto jpeg_enc_exit;
    }
    size_t written = fwrite(outbuf, 1, out_len, out);
    int close_ret = fclose(out);
    if (written != (size_t)out_len || close_ret != 0) {
        ESP_LOGE(TAG, "Failed to save JPEG: written=%u, expected=%d, close=%d",
                 (unsigned)written, out_len, close_ret);
        goto jpeg_enc_exit;
    }
    save_ret = ESP_OK;
    ESP_LOGI(TAG, "JPEG file saved to %s (%d bytes)", output_path, out_len);

jpeg_enc_exit:
    jpeg_enc_close(jpeg_enc);
    if (outbuf != NULL) {
        free(outbuf);
    }
    if (converted_buf != NULL) {
        heap_caps_free(converted_buf);
    }
    if (save_ret != ESP_OK) {
        return save_ret;
    }
#endif  // CONFIG_ESP_BOARD_DEV_FS_FAT_SUPPORT

    return ESP_OK;
}

static void camera_capability_print(const struct v4l2_capability *cap)
{
    struct v4l2_capability capability = *cap;
    ESP_LOGI(TAG, "version: %d.%d.%d", (uint16_t)(capability.version >> 16),
             (uint8_t)(capability.version >> 8),
             (uint8_t)capability.version);
    ESP_LOGI(TAG, "driver:  %s", capability.driver);
    ESP_LOGI(TAG, "card:    %s", capability.card);
    ESP_LOGI(TAG, "bus:     %s", capability.bus_info);
    ESP_LOGI(TAG, "capabilities:");
    if (capability.capabilities & V4L2_CAP_VIDEO_CAPTURE) {
        ESP_LOGI(TAG, "\tVIDEO_CAPTURE");
    }
    if (capability.capabilities & V4L2_CAP_READWRITE) {
        ESP_LOGI(TAG, "\tREADWRITE");
    }
    if (capability.capabilities & V4L2_CAP_ASYNCIO) {
        ESP_LOGI(TAG, "\tASYNCIO");
    }
    if (capability.capabilities & V4L2_CAP_STREAMING) {
        ESP_LOGI(TAG, "\tSTREAMING");
    }
    if (capability.capabilities & V4L2_CAP_META_OUTPUT) {
        ESP_LOGI(TAG, "\tMETA_OUTPUT");
    }
    if (capability.capabilities & V4L2_CAP_TIMEPERFRAME) {
        ESP_LOGI(TAG, "\tTIMEPERFRAME");
    }
    if (capability.capabilities & V4L2_CAP_DEVICE_CAPS) {
        ESP_LOGI(TAG, "device capabilities:");
        if (capability.device_caps & V4L2_CAP_VIDEO_CAPTURE) {
            ESP_LOGI(TAG, "\tVIDEO_CAPTURE");
        }
        if (capability.device_caps & V4L2_CAP_READWRITE) {
            ESP_LOGI(TAG, "\tREADWRITE");
        }
        if (capability.device_caps & V4L2_CAP_ASYNCIO) {
            ESP_LOGI(TAG, "\tASYNCIO");
        }
        if (capability.device_caps & V4L2_CAP_STREAMING) {
            ESP_LOGI(TAG, "\tSTREAMING");
        }
        if (capability.device_caps & V4L2_CAP_META_OUTPUT) {
            ESP_LOGI(TAG, "\tMETA_OUTPUT");
        }
        if (capability.device_caps & V4L2_CAP_TIMEPERFRAME) {
            ESP_LOGI(TAG, "\tTIMEPERFRAME");
        }
    }
}

static esp_err_t camera_capture_stream(const char *cam_dev_path)
{
    int fd;
    esp_err_t ret = ESP_FAIL;
    struct v4l2_capability capability;
    const int type = V4L2_BUF_TYPE_VIDEO_CAPTURE;

    fd = open(cam_dev_path, O_RDONLY);
    if (fd < 0) {
        ESP_LOGE(TAG, "failed to open device");
        return ESP_FAIL;
    }

    if (ioctl(fd, VIDIOC_QUERYCAP, &capability)) {
        ESP_LOGE(TAG, "failed to get capability");
        ret = ESP_FAIL;
        goto exit_0;
    }

    camera_capability_print(&capability);

    for (int fmt_index = 0;; fmt_index++) {
        struct v4l2_fmtdesc fmtdesc = {
            .index = fmt_index,
            .type = type,
        };

        // Trying to get all supported formats
        if (ioctl(fd, VIDIOC_ENUM_FMT, &fmtdesc) != 0) {
            break;
        }
        struct v4l2_format format = {
            .type = type,
        };
        if (ioctl(fd, VIDIOC_G_FMT, &format) != 0) {
            ESP_LOGE(TAG, "failed to get format");
            ret = ESP_FAIL;
            goto exit_0;
        }

        ESP_LOGI(TAG, "Capture format: %s, frame size: %" PRIu32 "x%" PRIu32 ", for %d seconds:",
                 (char *)fmtdesc.description, format.fmt.pix.width, format.fmt.pix.height,
                 CAPTURE_SECONDS);
        // Test for only the first format
        ret = camera_capture_stream_by_format(fd, type, fmtdesc.pixelformat, format.fmt.pix.width, format.fmt.pix.height);
        if (ret != ESP_OK) {
            ESP_LOGE(TAG, "Failed to capture stream by format %s", (char *)fmtdesc.description);
            goto exit_0;
        } else {
            ESP_LOGI(TAG, "Captured stream by format %s succeed", (char *)fmtdesc.description);
            goto exit_0;
        }
    }

exit_0:
    close(fd);
    return ret;
}

esp_err_t test_dev_camera()
{
    dev_camera_handle_t *camera_handle = NULL;
    esp_err_t ret = esp_board_manager_get_device_handle(BMGR_TEST_NAME_CAMERA, (void **)&camera_handle);
    if (ret != ESP_OK) {
        ESP_LOGE(TAG, "Failed to get camera device");
        return ret;
    }

    ret = camera_capture_stream(camera_handle->dev_path);
    if (ret != ESP_OK) {
        ESP_LOGE(TAG, "Failed to capture stream");
        return ret;
    }

    return ESP_OK;
}

esp_err_t test_dev_camera_deinit_busy(void)
{
    esp_err_t ret = esp_board_manager_init_device_by_name(BMGR_TEST_NAME_CAMERA);
    if (ret != ESP_OK) {
        return ret;
    }

    dev_camera_handle_t *camera_handle = NULL;
    ret = esp_board_manager_get_device_handle(BMGR_TEST_NAME_CAMERA, (void **)&camera_handle);
    int fd = -1;
    if (ret == ESP_OK && camera_handle != NULL && camera_handle->dev_path != NULL) {
        fd = open(camera_handle->dev_path, O_RDONLY);
    }
    if (fd < 0) {
        ESP_LOGE(TAG, "Failed to open the camera for the busy deinit test");
        esp_err_t cleanup_ret = esp_board_manager_deinit_device_by_name(BMGR_TEST_NAME_CAMERA);
        if (cleanup_ret != ESP_OK) {
            ESP_LOGE(TAG, "Camera cleanup failed: %s. Restart the board", esp_err_to_name(cleanup_ret));
        }
        return ret != ESP_OK ? ret : ESP_FAIL;
    }

    ret = esp_board_manager_deinit_device_by_name(BMGR_TEST_NAME_CAMERA);
    if (close(fd) != 0) {
        ESP_LOGE(TAG, "Failed to close the camera. Restart the board");
        return ESP_FAIL;
    }
    if (ret == ESP_OK) {
        ESP_LOGE(TAG, "Camera deinit succeeded with V4L2 open. Check for other camera references");
        return ESP_FAIL;
    }

    ESP_LOGW(TAG, "Camera deinit failed as expected. Restart the board before running other tests");
    ret = esp_board_manager_get_device_handle(BMGR_TEST_NAME_CAMERA, (void **)&camera_handle);
    if (ret != ESP_BOARD_ERR_MANAGER_DEVICE_NOT_FOUND || camera_handle != NULL) {
        ESP_LOGE(TAG, "Expected no camera handle after failed deinit, got %s", esp_err_to_name(ret));
        return ESP_FAIL;
    }
    ret = esp_board_manager_init_device_by_name(BMGR_TEST_NAME_CAMERA);
    if (ret != ESP_ERR_INVALID_STATE) {
        ESP_LOGE(TAG, "Expected camera init to be blocked after failed deinit, got %s", esp_err_to_name(ret));
        return ESP_FAIL;
    }
    return ESP_OK;
}
