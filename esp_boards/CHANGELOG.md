# Changelog

## Unreleased

### Breaking Changes

- ESP32-P4-Function-EV-Board (`esp32_p4_function_ev_board`) and ESP32-P4-EYE (`esp32_p4_eye`) now build for ESP32-P4 chip revision v1.x (`CONFIG_ESP32P4_SELECTS_REV_LESS_V3=y`, `CONFIG_ESP32P4_REV_MIN_100=y`), which these boards carry. They previously used the ESP-IDF default of revision v3.1 or later, whose firmware does not boot on them. Projects that used these board names for ESP32-P4X boards must switch to the board names below.

### Features

- Added ESP32-P4X-Function-EV-Board (`esp32_p4x_function_ev_board`) and ESP32-P4X-EYE (`esp32_p4x_eye`) for ESP32-P4 chip revision v3.1 or later.

### Bug Fixes

- Use USB-Serial/JTAG as the primary console on ESP32-C3-DevKit-RUST-1, ESP32-C3-DevKit-RUST-2, ESP32-S3-BOX-Lite, ESP32-S3-EYE, ESP32-P4X-C5-Function-EV-Board, ESP-DualKey and ESP-SensairShuttle. Their only USB port is the chip's USB-Serial/JTAG, which the default console configuration used for output only, so console input never reached the application.
- Keep the ESP-VoCat V1.2 green LED off during device initialization with `init_level: 1`. The LED is active-low, so the default initialization at `active_level` turned it on at every boot.

## 0.7.3

### Bug Fixes

- Use the official CST9220 touch driver (`^0.1.2`) on ESP-Mosaico for native contact IDs and correct handling of unusable reports and multi-touch releases.
- Reset the ESP32-S3-Korvo-2 V3 LCD through TCA9554 pin 2 before panel initialization so controller state is reset after an MCU restart.
- Declare the ESP32-LyraT-Mini V1.1 ADC's dependency on the DAC so the DAC is initialized first, including when the ADC is initialized individually, and retained until ADC cleanup.
- Keep the ESP-Mosaico vibration motor off during device initialization with `init_level: 0`; this setting requires ESP Board Manager `0.7.6` or later.
- Fixed the ESP-Mosaico USB CDC console: it now reports the base MAC as its USB serial number, stops the USB OTG HS controller before a software restart so its DMA cannot corrupt the next image, and mirrors ESP_LOG output to the ESP-IDF console (`CONFIG_USB_HS_CONSOLE_USB_CDC_MIRROR_LOG_TO_CONSOLE`), which now stays on UART0 instead of `CONFIG_ESP_CONSOLE_NONE`.

### Modifications

- Increase the ESP32-S3-Korvo-2 V3 LCD SPI transaction queue depth from 1 to 10 and maximum transfer size from 6400 to 32000 bytes.
- Remove the explicit `lcd_power_ctrl` dependencies from the ESP-Mosaico LCD and camera; power setup now relies on `power_ctrl_device`.
- Correct ESP32-S3-BOX-3 LCD model and driver comments without changing its configuration values.

## 0.7.2

### Features

- Added the ESP32-S3-BOX-Lite front-key ADC button group, the ESP32-C3-Lyra WS2812C system LED, and the ESP32-LyraT V4.3 green LED.
- ESP32-P4X-C5-Function-EV-Board now declares the `ethernet` device (IP101GR, RMII).

### Bug Fixes

- Skip automatic initialization of the BOOT button and its GPIO on ESP32-P4-Function-EV-Board and ESP32-P4X-C5-Function-EV-Board because GPIO35 is shared with the Ethernet RMII TXD1 pin.

## 0.7.1

### Features

- ESP32-S31-Function-CoreBoard-1, ESP32-Ethernet-Kit, and ESP32-P4-Function-EV-Board now declare the `ethernet` device.
- Added the `battery_monitor` custom device for ESP-Mosaico's BQ27220 fuel gauge, with explicit initialization, revision-aware shared I2C access, and a configurable design capacity (65 mAh by default).

### Bug Fixes

- Use the PHY's external RMII reference clock input on the stock ESP32-Ethernet-Kit assembly, and skip automatic initialization of the BOOT button and its GPIO because GPIO0 is shared with that clock.

## 0.7.0~1

### Bug Fixes

- Removed camera sensor format, gain, statistics, and IPA configuration defaults from board sdkconfig defaults, retaining sensor enable and auto-detection options so applications can select their own camera settings.
- `esp32_s3_korvo_2_3` now uses the SC101IOT driver default of UYVY 1280x720 at 15 fps; applications requiring UYVY 640x480 at 15 fps must enable and select that mode explicitly.

## 0.7.0

### Features

- Extended ESP-Mosaico to support v1.0/v1.2 pin layouts and a left-slot DVP camera with USB HS CDC console support.

### Bug Fixes

- Skipped automatic initialization of boot GPIO resources that conflict with I2S or LCD SPI on LyraT, Korvo-2, and Vaquita-DSPG boards.

## 0.6.1~1

### Features

- Enabled SC101IOT DVP auto-detect on **ESP32-S31-Korvo-1** alongside OV3660.

### Bug Fixes

- Made the OV3660 SCCB soft-reset in **ESP32-S31-Korvo-1** camera bring-up non-fatal so a populated SC101IOT module can still be detected.

## 0.6.1

### Features

- Added board definitions for ESP32-C3-LCDKit, ESP32-LCDKit, ESP32-MeshKit-Sense, ESP32-P4X-C5-Function-EV-Board, ESP-DualKey, ESP-Mosaico, ESP-SensairShuttle, ESP Thread Border Router, and the ESP32-C3/C5/C6/H2/S3/ESP32 DevKit families.
- Added board definitions for ESP32-C3-AWS-ExpressLink-DevKit, ESP32-C3 DevKit Rust 1/2, ESP32-Ethernet-Kit, ESP32-PICO DevKitM-2, ESP32-PICO-KIT/KIT-1, ESP32-S3-EYE, ESP32-S3-Korvo-1, ESP32-S3-USB-OTG, ESP32-Sense-Kit, and ESP32-Vaquita-DSPG.

### Modifications

- Added configured boot-button resources and normalized device/peripheral YAML formatting across supported official boards.
- Updated optional LCD, touch, and IO-expander factory implementations for amend and `gen_skip` compatibility.

## 0.6.0

### Modifications

- Migrated official board device peripheral references to role-specific selectors.
- Updated LCD device configurations to use the generated frame-format model where application pixel byte order must be identified.
- Fixed I2S slot configurations on some boards to ensure that the total slot count and slot mask match the actual ADC/DAC channel configuration of the codec.

## 0.5.4~1

### Bug Fixes

- Aligned the **ESP32-P4-Function-EV-Board** DSI LCD `bits_per_pixel` setting with its RGB565 color format.

## 0.5.4

### Modifications

- Migrated official audio codec board configurations to the `esp_codec_dev` 2.0 initialization layout (`sys_cfg`, `adc_cfg`, `dac_cfg`, and explicit PA GPIO fields).
- Added explicit camera XCLK and sensor bring-up sequencing for the **ESP32-S31-Korvo-1** DVP camera.

### Bug Fixes

- Corrected the default PSRAM frequency to 200 MHz for **ESP32-S31-Function-Coreboard-1** and **ESP32-S31-Korvo-1**.

## 0.5.3~1

### Bug Fixes

- Corrected the **ESP32-S31-Korvo-1** button labels.

## 0.5.3

### Bug Fixes

- Corrected the **ESP32-LyraT-Mini** flash size default to match the board hardware.

## 0.5.2

### Bug Fixes

- Re-enabled the `adc_oneshot` peripheral on **ESP32-S31-Korvo-1** that was mistakenly commented out, restoring ADC button support, and adjusted its attenuation and bit width to the SoC defaults.
- Fixed the **ESP32-S31-Korvo-1** SD-card `power_ctrl` device to declare `peripherals` at the device top level instead of nesting it under `config`, matching the current device schema.
- Guarded the GT1151 touch factory entry on the **ESP32-S3-LCD-EV-Board** 800x480 sub-board behind an internal macro so the setup source compiles whether or not the touch driver header is present.

### Modifications

- Corrected IO expander initialization ordering: added `depends_on: gpio_expander` to the **ESP32-S3-LCD-EV-Board** display panel and removed the redundant dependency from the **ESP32-S3-Korvo-2 V3.1** LCD touch device.
- Removed the redundant `CONFIG_ESP_VIDEO_ENABLE_SWAP_BYTE` and `CONFIG_ESP_VIDEO_ENABLE_SWAP_BYTE_RISCV` defaults from **ESP32-S31-Korvo-1**.

## 0.5.1

### Features

- Added full board support for **ESP32-P4-EYE**, including PDM microphone, SDMMC SD card, SPI LCD, CSI camera, GPIO buttons, flashlight LED, and power controls.
- Added board support for **ESP32-LyraT V4.3**, including ES8388 audio codec and SD card.

### Bug Fixes

- Updated ESP32-P4-Function-EV-Board, ESP32-S3-Korvo-2 V3.1, and ESP32-S3-LCD-EV-Board setup code to use the Board Manager aggregate include header.
- Guarded optional LCD, touch, and IO expander factory entries behind detected component headers so board setup sources can compile when optional driver dependencies are not enabled.

## 0.5.0 (Initial Release)

### Features

- Initial release with official Espressif board definitions:
  - ESP32-C3-Lyra (`esp32_c3_lyra`)
  - ESP32-LyraT-Mini (`esp32_lyrat_mini_1_1`)
  - ESP32-P4-Function-EV-Board (`esp32_p4_function_ev_board`)
  - ESP32-S31-Function-Coreboard-1 (`esp32_s31_function_coreboard_1`)
  - ESP32-S31-Korvo-1 (`esp32_s31_korvo_1`)
  - ESP32-S3-BOX-3 (`esp32_s3_box_3`)
  - ESP32-S3-BOX-Lite (`esp32_s3_box_lite`)
  - ESP32-S3-Korvo-2 V3.1 (`esp32_s3_korvo_2_3`)
  - ESP32-S3-LCD-EV-Board (`esp32_s3_lcd_ev_board`)
  - ESP-VoCat V1.0 (`esp_vocat_1_0`)
  - ESP-VoCat V1.2 (`esp_vocat_1_2`)
