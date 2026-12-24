# ESP Board Manager

[中文版](README_CN.md)

- Official Website: [https://board-manager.espressif.com/en](https://board-manager.espressif.com/en)
- Board Manager Community: [https://board-manager.espressif.com/en/community](https://board-manager.espressif.com/en/community)
- Online Configurator: [https://board-manager.espressif.com/en/configurator](https://board-manager.espressif.com/en/configurator)
- Online Documentation: [Espressif Board Manager Guide](https://docs.espressif.com/projects/esp-board-manager/en/latest/index.html)

This is a board management component developed by Espressif that focuses on the initialization of development board devices. It uses YAML files to describe the configuration of the main controller and external functional devices, automatically generates configuration code, and simplifies the process of adding new boards. It provides a unified device management interface, which not only improves the reusability of device initialization code but also simplifies the adaptation of applications to various development boards.

> **Version Requirements:** Compatible with ESP-IDF release/v5.4 (>= v5.4.4), release/v5.5 (>= v5.5.3), release/v6.0 and later.

## Features

* **YAML Configuration**: Configure peripherals and devices using YAML files
* **Code Generation**: Automatically generate C code from YAML configurations
* **Flexible Board Management**: Provides a unified initialization process and supports modular board customization
* **Unified API Interface**: Use consistent APIs to access peripherals and devices across different board configurations
* **Automatic Dependency Management**: Automatically update `idf_component.yml` files based on peripheral and device dependencies
* **Extensible Architecture**: Allows easy integration of new peripherals and devices, including support for different versions of existing components
* **Comprehensive Error Management**: Provides unified error codes and robust error handling with detailed messages
* **Low Memory Footprint**: Stores only necessary runtime pointers in RAM; configuration data remains read-only in flash

## Project Structure

```
esp_board_manager/
├── src/             # Source files
├── include/         # Public header files
├── private_inc/     # Private header files
├── peripherals/     # Peripheral implementations (periph_gpio, periph_i2c, etc.)
├── devices/         # Device implementations (dev_audio_codec, dev_display_lcd, etc.)
├── boards/          # Board-specific configurations (YAML files, setup_device.c)
├── generators/      # Code generation system
├── gen_codes/                  # Generated files (auto-created)
│   └── Kconfig.in              # Unified Kconfig menu
├── CMakeLists.txt              # Component build configuration
├── idf_component.yml           # Component manifest
├── gen_bmgr_config_codes.py    # Main code generation script
├── idf_ext.py                  # IDF action extension
├── README.md                   # This file
├── README_CN.md                # Chinese version
├── user project components/gen_bmgr_codes/ # Generated board configuration files (auto-created)
│   ├── gen_board_periph_config.c
│   ├── gen_board_periph_handles.c
│   ├── gen_board_device_config.c
│   ├── gen_board_device_handles.c
│   ├── gen_board_info.c
│   ├── gen_board_metadata.yaml
│   ├── board_manager.defaults
│   ├── CMakeLists.txt
│   ├── idf_component.yml
│   ├── gen_board_device_custom.h    # Optional, only when custom device structs are generated
│   ├── gen_board_device_defines.h   # Optional compile-time device macros (--gen-defines)
│   └── Kconfig.projbuild            # Generated for the currently selected board
```

## Quick Start

### Preferred Setup: Install `esp-bmgr-assist`

Use `esp-bmgr-assist` as the default entry point. It hooks into the `idf.py` startup flow, automatically discovers the ESP Board Manager component in the current project, and add them to `IDF_EXTRA_ACTIONS_PATH`. Install it once in an activated ESP-IDF Python environment(Execute `./install.sh` and `. ./export.sh` under the IDF directory to activate the IDF environment), and any other project using the same environment can use it too. As long as the project has correctly added the `esp_board_manager` dependency, you usually do not need to configure `IDF_EXTRA_ACTIONS_PATH` manually.

Run the following commands in an activated ESP-IDF Python environment:

```bash
# First-time install
pip install esp-bmgr-assist

# Upgrade later
pip install --upgrade esp-bmgr-assist
```

If PyPI access is slow, use the Tsinghua PyPI mirror:

```bash
pip install esp-bmgr-assist -i https://pypi.tuna.tsinghua.edu.cn/simple
```

Tool link: [`esp-bmgr-assist`](https://pypi.org/project/esp-bmgr-assist/)

> **Note:** `esp-bmgr-assist` is only used to avoid manual `IDF_EXTRA_ACTIONS_PATH` configuration. Continue reading this document to add the `esp_board_manager` dependency to your project and learn the basic Board Manager commands.

### 1. Add Dependency

#### 1.1 Automatically Download ESP Board Manager Component from Component Registry

Run `idf.py add-dependency espressif/esp_board_manager` from the root of your ESP-IDF project. Alternatively, edit `main/idf_component.yml` as shown below. If the file already has a `dependencies` section, add the component under it.

```yaml
dependencies:
  espressif/esp_board_manager:
    version: "*"
    require: public
```

With `esp-bmgr-assist` installed, the first `idf.py bmgr` command can download the component into `managed_components/espressif__esp_board_manager/` in your project.

#### 1.2 Use Local ESP Board Manager Component

To use a local checkout, use the following entry in `main/idf_component.yml` instead. Set `override_path` to the local `esp_board_manager` component directory. `esp-bmgr-assist` loads the `bmgr` command from that directory.

```yaml
dependencies:
  espressif/esp_board_manager:
    override_path: /path/to/esp_board_manager
    require: public
```

### 2. Scan Boards and Select Board

ESP Board Manager supports IDF action extension, providing seamless integration with the ESP-IDF build system. Use **`idf.py bmgr`** with the same options as before; **`idf.py gen-bmgr-config`** remains available as a legacy alias. Do not combine `bmgr` and `gen-bmgr-config` in one `idf.py` line, and always pass the board with **`-b`** (board names are not accepted as a bare extra argument after the action).

You can use the `-l` option to verify that the component path configuration is correct and print available boards. An optional filter matches `chip` from `board_info.yaml` or a board-component name (full `espressif/esp_boards` or short `esp_boards`):

```bash
# List all available boards
idf.py bmgr -l

# List boards for one chip or one board component
idf.py bmgr -l esp32s3
idf.py bmgr -l esp_boards
```

By default, ESP Board Manager scans boards from:

- Components downloaded to `managed_components`
- The project `components/` directory, which takes priority over `managed_components` when the same board name exists in both places
- Board components specified in `main/idf_component.yml`, including local board components specified through `override_path/path`
- The directory specified by `-c`

Auto-amend also searches the default scan paths (including project `components/`, managed board components, and `-c` paths) for a directory named after the selected board that contains `board_amend.yaml`. Therefore, placing an overlay at `components/board_overlays/<board_name>/` lets `idf.py bmgr -b <board_name>` apply it automatically without `-c`. Use `-c <overlay_root>` when the overlay root is outside those scan paths. The directory must contain `board_amend.yaml` and must not also be a complete board directory.

Select one board from the project root. The command below selects ESP-VoCat 1.2. For ESP32-S3-DevKitC-1, use `idf.py bmgr -b esp32_s3_devkitc_1` instead. You can also replace the board name with its index from the current `idf.py bmgr -l` output.

```bash
idf.py bmgr -b esp_vocat_1_2
```

Check `Resolved board` in the log. BMGR writes the generated configuration to `components/gen_bmgr_codes/` in your project. The log lists the Board Manager component directory separately. For a Registry installation, this directory is typically `managed_components/espressif__esp_board_manager/`.

To switch boards, run `idf.py bmgr -b <board>` with the new board name. See [Command Line Options](#command-line-options) for more options.

> **Note:** Ensure `components/gen_bmgr_codes` is up to date (run `idf.py bmgr -b <board>` or `idf.py gen-bmgr-config -b <board>`) before building; CMake or compile may fail otherwise. If you already have `sdkconfig` and it disagrees with `board_manager.defaults`, the extension prints **warnings** only—you can skip them with `ESP_BOARD_MANAGER_SKIP_SDKCONFIG_CHECK=1`.

**Generated Configuration Files:**

- `components/gen_bmgr_codes/gen_board_periph_config.c` - Peripheral configuration
- `components/gen_bmgr_codes/gen_board_periph_handles.c` - Peripheral handles
- `components/gen_bmgr_codes/gen_board_device_config.c` - Device configuration
- `components/gen_bmgr_codes/gen_board_device_handles.c` - Device handles
- `components/gen_bmgr_codes/gen_board_info.c` - Board metadata
- `components/gen_bmgr_codes/gen_board_metadata.yaml` - Unified board metadata for tooling, including devices, peripherals, dependencies, and occupied IO
- `components/gen_bmgr_codes/board_manager.defaults` - Board-specific sdkconfig defaults and selected board symbols
- `components/gen_bmgr_codes/CMakeLists.txt` - Build system configuration
- `components/gen_bmgr_codes/idf_component.yml` - Component dependencies
- `components/gen_bmgr_codes/gen_board_device_custom.h` - Optional custom device struct definitions
- `components/gen_bmgr_codes/Kconfig.projbuild` - Current-board Kconfig definitions

**Generated Metadata YAML**

`components/gen_bmgr_codes/gen_board_metadata.yaml` is generated together with the C sources and provides a unified machine-readable board summary for tooling and inspection.

Typical structure:

```yaml
version: 1
board: esp32_s3_korvo_2_3
chip: esp32s3

devices:
  display_lcd:
    type: display_lcd
    sub_type: spi
    peripherals:
    - spi_display
    dependencies:
      espressif/esp_lcd_ili9341: '*'
    io:
      dc_gpio_num: 10

peripherals:
  i2c_master:
    type: i2c
    role: master
    io:
      sda_io_num: 17
      scl_io_num: 18
```

Metadata rules:

- `devices.*.dependencies` mirrors the board YAML `dependencies` field.
- `devices.*.peripherals` lists dependent peripheral names only; peripheral IO is not expanded into the device entry.
- `devices.*.io` only contains IO configured directly by that device.
- `peripherals.*.io` only contains IO owned by that peripheral.
- Empty root fields such as `sub_type`, `role`, `format`, `dependencies`, `peripherals`, and `io` are omitted from the YAML output.

> **Note:** If you encounter problems, refer to the [Troubleshooting](#troubleshooting) section.

### 3. Use in Your Application

Replace the contents of the C source file that defines `app_main` in your project (for example, `main/main.c`) with the code below. The same code prints board information on both boards.

- **ESP-VoCat 1.2** reads the `display_lcd` configuration and prints `LCD resolution: 360 x 360`. Reading the configuration does not initialize the display or draw an image.
- **ESP32-S3-DevKitC-1 v1.1** initializes `led_strip`, lights the onboard RGB LED green, and releases the driver. The default board configuration uses GPIO38. On v1.0, the LED is wired to GPIO48.

```c
#include <stddef.h>
#include "sdkconfig.h"
#include "esp_err.h"
#include "esp_log.h"
#include "esp_board_manager_includes.h"

void app_main(void)
{
    ESP_ERROR_CHECK(esp_board_manager_print_board_info());

#ifdef CONFIG_ESP_BOARD_DEV_DISPLAY_LCD_SUPPORT
    if (esp_board_manager_check_name("display_lcd")) {
        void *config = NULL;
        ESP_ERROR_CHECK(esp_board_manager_get_device_config("display_lcd", &config));
        const dev_display_lcd_config_t *lcd = config;
        ESP_LOGI("main", "LCD resolution: %d x %d", lcd->lcd_width, lcd->lcd_height);
    }
#endif

#ifdef CONFIG_ESP_BOARD_DEV_LED_STRIP_SUPPORT
    if (esp_board_manager_check_name("led_strip")) {
        ESP_ERROR_CHECK(esp_board_manager_init_device_by_name("led_strip"));
        void *handle = NULL;
        ESP_ERROR_CHECK(esp_board_manager_get_device_handle("led_strip", &handle));
        const dev_led_strip_handles_t *led = handle;
        ESP_ERROR_CHECK(led_strip_set_pixel(led->strip_handle, 0, 0, 16, 0));
        ESP_ERROR_CHECK(led_strip_refresh(led->strip_handle));
        ESP_ERROR_CHECK(esp_board_manager_deinit_device_by_name("led_strip"));
    }
#endif
}
```

The `#ifdef` guards compile only the enabled device types. At runtime, `esp_board_manager_check_name()` checks for the name on the selected board. Both getters take a `void **` output argument. Pass the address of a `void *` variable, then assign the result to a typed pointer.

Build and flash from the project root. Replace `PORT` with your board's serial port.

```bash
idf.py build
idf.py -p PORT flash monitor
```

To draw on the display or play audio, see the [LVGL display example](https://components.espressif.com/components/espressif/esp_board_manager/examples/display_lvgl?language=en) and the [embedded music example](https://components.espressif.com/components/espressif/esp_board_manager/examples/play_embed_music?language=en).

## Supported Components

### Supported Boards

Starting from version `0.5.12`, ESP Board Manager moves board definitions out of the `esp_board_manager` component and provides them through standalone board-pack components.

For officially sold Espressif development boards, board definitions have been migrated to the `espressif/esp_boards` component. The `esp_board_manager` component depends on it by default, so users can still list and select these official boards directly with `idf.py bmgr -l`.

Links:

- GitHub: [espressif/esp-board-manager/tree/main/esp_boards](https://github.com/espressif/esp-board-manager/tree/main/esp_boards)
- ESP Component Registry: [espressif/esp_boards](https://components.espressif.com/components/espressif/esp_boards)

For boards that are not officially sold by Espressif, standalone board-pack components are also available. Add the following components to your project dependencies when needed:

- `espressif/esp_friends_boards`
  - GitHub: [espressif/esp-board-manager/tree/main/esp_friends_boards](https://github.com/espressif/esp-board-manager/tree/main/esp_friends_boards)
  - ESP Component Registry: [espressif/esp_friends_boards](https://components.espressif.com/components/espressif/esp_friends_boards)

- `espressif/m5stack_boards`
  - GitHub: [espressif/esp-board-manager/tree/main/m5stack_boards](https://github.com/espressif/esp-board-manager/tree/main/m5stack_boards)
  - ESP Component Registry: [espressif/m5stack_boards](https://components.espressif.com/components/espressif/m5stack_boards)

- `waveshare/waveshare_boards`
  - GitHub: [waveshareteam/waveshare_boards](https://github.com/waveshareteam/waveshare_boards)
  - ESP Component Registry: [waveshare/waveshare_boards](https://components.espressif.com/components/waveshare/waveshare_boards)

- `guition/guition_boards`
  - GitHub: [Guition-JC/Guition](https://github.com/Guition-JC/Guition)
  - ESP Component Registry: [guition/guition_boards](https://components.espressif.com/components/guition/guition_boards)

- `lilygo/lilygo_boards`
  - GitHub: [Xinyuan-LilyGO/LilyGoLib/tree/master/lilygo_boards](https://github.com/Xinyuan-LilyGO/LilyGoLib/tree/master/lilygo_boards)
  - ESP Component Registry: [lilygo/lilygo_boards](https://components.espressif.com/components/lilygo/lilygo_boards)

### Supported Device Types

| Device Name | Description | Type | Subtype | Peripheral | Reference YAML | Examples |
|---|---|---|---|---|---|---|
| `audio_dac`<br/>`audio_adc` | Audio codec | audio_codec | - | i2s<br/>i2c | [`dev_audio_codec`](devices/dev_audio_codec/dev_audio_codec.yaml) | **[`test_dev_audio_codec.c`](test_apps/main/test_dev_audio_codec.c)** <br/>Audio codec with DAC/ADC, SD card playback, recording, and loopback testing |
| `display_lcd` | LCD | display_lcd | dsi<br/>spi<br/>parlio<br/>rgb<br/>rgb_3wire_spi<br/>i80 | dsi<br/>spi | [`dev_display_lcd`](devices/dev_display_lcd/dev_display_lcd.yaml) | **[`test_dev_lcd_lvgl.c`](test_apps/main/test_dev_lcd_lvgl.c)** <br/>LCD display with LVGL, touch screen, and backlight control |
| `fs_fat` | FAT filesystem device | fs_fat | sdmmc<br/>spi | sdmmc<br/>spi | [`dev_fs_fat`](devices/dev_fs_fat/dev_fs_fat.yaml) | **[`test_dev_fs_fat.c`](test_apps/main/test_dev_fs_fat.c)** <br/>SD card operations and FATFS file system testing |
| `fs_spiffs` | SPIFFS filesystem device | fs_spiffs | - | - | [`dev_fs_spiffs`](devices/dev_fs_spiffs/dev_fs_spiffs.yaml) | **[`test_dev_fs_spiffs.c`](test_apps/main/test_dev_fs_spiffs.c)** <br/>SPIFFS file system testing |
| `littlefs` | LittleFS filesystem device | littlefs | flash<br/>sdmmc<br/>spi | sdmmc<br/>spi | [`dev_littlefs`](devices/dev_littlefs/dev_littlefs.yaml) | **[`test_dev_littlefs.c`](test_apps/main/test_dev_littlefs.c)** <br/>LittleFS file system testing |
| `lcd_touch` | Touch screen | lcd_touch | i2c | i2c | [`dev_lcd_touch`](devices/dev_lcd_touch/dev_lcd_touch.yaml) | **[`test_dev_lcd_lvgl.c`](test_apps/main/test_dev_lcd_lvgl.c)** <br/>LCD display with LVGL, touch screen, and backlight control |
| `power_ctrl` | Power control device | power_ctrl | gpio | gpio | [`dev_power_ctrl`](devices/dev_power_ctrl/dev_power_ctrl.yaml) | - |
| `gpio_ctrl` | GPIO control device | gpio_ctrl | - | gpio | [`dev_gpio_ctrl`](devices/dev_gpio_ctrl/dev_gpio_ctrl.yaml) | - |
| `lcd_brightness` | LEDC control device | ledc_ctrl | - | ledc | [`dev_ledc_ctrl`](devices/dev_ledc_ctrl/dev_ledc_ctrl.yaml) | **[`test_dev_ledc.c`](test_apps/main/test_dev_ledc.c)** <br/>LEDC device for PWM and backlight control |
| `gpio_expander` | GPIO expander chip | gpio_expander | - | i2c | [`dev_gpio_expander`](devices/dev_gpio_expander/dev_gpio_expander.yaml) | **[`test_dev_gpio_expander.c`](test_apps/main/test_dev_gpio_expander.c)**<br/>GPIO expander chip testing |
| `camera` | Camera | camera | dvp<br/>csi | i2c<br/>ldo | [`dev_camera`](devices/dev_camera/dev_camera.yaml) | **[`test_dev_camera.c`](test_apps/main/test_dev_camera.c)** <br/>Testing Camera sensor's video stream capture capability |
| `button` | Button | button | gpio<br/>adc_single<br/>adc_multi<br/>custom | gpio<br/>adc | [`dev_button`](devices/dev_button/dev_button.yaml) | **[`test_dev_button.c`](test_apps/main/test_dev_button.c)** <br/>Button testing |
| `knob` | Quadrature knob | knob | gpio | - | [`dev_knob`](devices/dev_knob/dev_knob.yaml) | **[`test_dev_knob.c`](test_apps/main/test_dev_knob.c)** <br/>Standalone knob event and count testing |
| `led_strip` | LED strip | led_strip | rmt<br/>spi | - | [`dev_led_strip`](devices/dev_led_strip/dev_led_strip.yaml) | **[`test_dev_led_strip.c`](test_apps/main/test_dev_led_strip.c)** <br/>LED strip initialization and control testing |
| `ethernet` | Internal EMAC + PHY | ethernet | emac_rmii / emac_rgmii | - | [`dev_ethernet`](devices/dev_ethernet/dev_ethernet.yaml) | **[`test_dev_ethernet.c`](test_apps/main/test_dev_ethernet.c)** <br/>Ethernet handle and link testing |

> For the same device, we will no longer distinguish types by interface. For example, `dev_fatfs_sdcard` and `dev_fatfs_sdcard_spi` will be unified under `fs_fat` for management, and `dev_display_lcd_spi` will also be changed to use `dev_display_lcd` for management.

### Supported Peripheral Types

| Peripheral Name | Description | Type | Role | Reference YAML | Examples |
|---|---|---|---|---|---|
| `i2c_master` | I2C communication | i2c | master<br/>slave | [`periph_i2c`](peripherals/periph_i2c/periph_i2c.yml) | **[`test_periph_i2c.c`](test_apps/main/periph/test_periph_i2c.c)**<br/>I2C peripheral for device communication |
| `spi_master`<br/>`spi_display`<br/>... | SPI communication | spi | master<br/>slave | [`periph_spi`](peripherals/periph_spi/periph_spi.yml) | - |
| `i2s_audio_out`<br/>`i2s_audio_in` | Audio interface | i2s | master<br/>slave | [`periph_i2s`](peripherals/periph_i2s/periph_i2s.yml) | - |
| `gpio_pa_control`<br/>`gpio_backlight_control`<br/>... | General I/O | gpio | none | [`periph_gpio`](peripherals/periph_gpio/periph_gpio.yml) | **[`test_periph_gpio.c`](test_apps/main/periph/test_periph_gpio.c)**<br/>GPIO peripheral for digital I/O operations |
| `ledc_backlight` | LEDC control/PWM | ledc | none | [`periph_ledc`](peripherals/periph_ledc/periph_ledc.yml) | - |
| `uart_1` | UART communication | uart | tx<br/>rx | [`periph_uart`](peripherals/periph_uart/periph_uart.yml) | **[`test_periph_uart.c`](test_apps/main/periph/test_periph_uart.c)**<br/>UART peripheral for serial port operations |
| `adc_unit_1` | ADC analog-to-digital conversion | adc | oneshot<br/>continuous | [`periph_adc`](peripherals/periph_adc/periph_adc.yml) | **[`test_periph_adc.c`](test_apps/main/periph/test_periph_adc.c)**<br/>ADC peripheral for measuring analog signals on specific analog IO pins |
| `rmt_tx`, `rmt_rx` | Infrared remote control | rmt | tx<br/>rx | [ESP-IDF 5.x](peripherals/periph_rmt/idf5/periph_rmt.yml) / [ESP-IDF 6.x](peripherals/periph_rmt/idf6/periph_rmt.yml) | **[`test_periph_rmt.c`](test_apps/main/periph/test_periph_rmt.c)**<br/>Using RMT peripherals to control the WS2812 LED strip |
| `pcnt_unit` | Pulse counter | pcnt | none | [`periph_pcnt`](peripherals/periph_pcnt/periph_pcnt.yml) | **[`test_periph_pcnt.c`](test_apps/main/periph/test_periph_pcnt.c)**<br/>Use the PCNT peripheral to decode the differential signals |
| `anacmpr_unit_0` | Analog comparator | anacmpr | none | [`periph_anacmpr`](peripherals/periph_anacmpr/periph_anacmpr.yml) | **[`test_periph_anacmpr.c`](test_apps/main/periph/test_periph_anacmpr.c)**<br/>Analog comparator peripheral for comparing source signals with reference signals |
| `dac_channel_0` | Digital-to-analog converter | dac | oneshot<br/>continuous<br/>cosine | [`periph_dac`](peripherals/periph_dac/periph_dac.yml) | **[`test_periph_dac.c`](test_apps/main/periph/test_periph_dac.c)**<br/>DAC peripheral for converting digital values to analog voltage |
| `mcpwm_group_0` | PWM generator | mcpwm | none | [ESP-IDF 5.x](peripherals/periph_mcpwm/idf5/periph_mcpwm.yml) / [ESP-IDF 6.x](peripherals/periph_mcpwm/idf6/periph_mcpwm.yml) | **[`test_periph_mcpwm.c`](test_apps/main/periph/test_periph_mcpwm.c)**<br/>Multi-function PWM generator peripheral |
| `sdm` | Sigma Delta modulator | sdm | none | [`periph_sdm`](peripherals/periph_sdm/periph_sdm.yml) | **[`test_periph_sdm.c`](test_apps/main/periph/test_periph_sdm.c)**<br/>SDM peripheral for pulse density modulation |
| `ldo_mipi` | LDO low-dropout linear regulator | ldo | none | [`periph_ldo`](peripherals/periph_ldo/periph_ldo.yml) | - |
| `dsi_display` | MIPI-DSI | dsi | none | [`periph_dsi`](peripherals/periph_dsi/periph_dsi.yml) | - |

> For commonly used device and peripheral names, we provide corresponding macro definitions that can be used directly. Please refer to [esp_board_manager_defs.h](include/esp_board_manager_defs.h).

## Command Line Options

**Board Selection and Discovery:**
```bash
-b, --board BOARD                # Board name, index, or board directory path
-c, --customer-path PATH         # Custom boards directory (supports one or more paths)
-a, --amend DIR                  # Apply an amend directory on top of the selected board (must contain board_amend.yaml)
-l, --list-boards [FILTER]       # List boards. Optional FILTER matches chip or component
-n, --new-board ARG              # Create a new board (idf.py action only)
```

**Generation Modes:**
```bash
--peripherals-only               # Generate peripheral outputs only; skip device generation
--devices-only                   # Generate device outputs only; peripherals are still loaded for reference
--kconfig-only                   # Generate Kconfig files only; skip board code generation and sdkconfig cleanup
--gen-defines                    # Generate gen_board_device_defines.h (off by default)
```

**SDKconfig Behavior:**
```bash
--skip-sdkconfig-check           # Skip sdkconfig consistency check
--skip-soc-capability-check      # Skip parser-stage SoC capability validation
-x, --clean                      # Delete generated .c/.h files, reset generated CMakeLists.txt/idf_component.yml, and remove board_manager.defaults
```

**Log Control:**
```bash
--log-level LEVEL                # DEBUG, INFO, WARNING, ERROR (default: INFO)
```

### Method 1: Using as IDF Action Extension (Recommended)

Use **`idf.py bmgr`** (preferred) or **`idf.py gen-bmgr-config`** (legacy) with the same options, for example:

```bash
# List available boards
idf.py bmgr -l
idf.py bmgr -l esp32s3
idf.py bmgr -l esp_boards

# Multiple -c roots; source labels use <root basename>/<relative parent>, or filter by the last segment
idf.py bmgr -c "./boards_a;./boards_b" -l espressif

# Specify board (name or index)
idf.py bmgr -b esp_vocat_1_0
idf.py bmgr -b 1

# Use custom board
idf.py bmgr -b my_board -c /path/to/custom/boards
idf.py bmgr -c ./boards -b esp32_S3_DevKitC_1

# Apply an amend on top of an existing board (the directory must contain board_amend.yaml)
idf.py bmgr -b esp32_s3_korvo_2_3 -a path/to/my_amend

# Create a new board in the default components directory
idf.py bmgr -n my_new_board

# Create a new board in a specified path
idf.py bmgr -n path/to/boards/my_new_board

# Generate Kconfig files only
idf.py bmgr -b esp_vocat_1_0 --kconfig-only

# Skip sdkconfig consistency check when reusing current sdkconfig
idf.py bmgr -b esp_vocat_1_0 --skip-sdkconfig-check

# Skip SoC capability validation for a board configuration
idf.py bmgr -b esp_vocat_1_0 --skip-soc-capability-check

# Clean generated files
idf.py bmgr -x
```

### Method 2: Using Standalone Script

You can also use the standalone script directly in the esp_board_manager directory, for example:

```bash
# List available boards
python gen_bmgr_config_codes.py -l
python gen_bmgr_config_codes.py -l esp32s3
python gen_bmgr_config_codes.py -l esp_boards

# Specify board with -b option (name or index)
python gen_bmgr_config_codes.py -b esp_vocat_1_0
python gen_bmgr_config_codes.py -b 1

# Use custom board
python gen_bmgr_config_codes.py 1 -c /custom/boards
python gen_bmgr_config_codes.py -b my_board -c /path/to/custom/boards

# Generate peripherals only
python gen_bmgr_config_codes.py -b esp_vocat_1_0 --peripherals-only

# Generate devices only
python gen_bmgr_config_codes.py -b esp_vocat_1_0 --devices-only

# Generate Kconfig files only
python gen_bmgr_config_codes.py -b esp_vocat_1_0 --kconfig-only

# Clean generated files
python gen_bmgr_config_codes.py --clean
```

Additional usage when using the standalone script directly:

```bash
# Read board selection from sdkconfig (if exists)
python gen_bmgr_config_codes.py

# Specify board as direct parameter (name or index)
# Using board naming or indexing parameters directly only works when the script is called directly
python gen_bmgr_config_codes.py esp32_s3_korvo_2_3
python gen_bmgr_config_codes.py 1
```

## Script Execution Flow

ESP Board Manager uses `gen_bmgr_config_codes.py` for code generation, which handles both Kconfig generation and board configuration generation in a unified workflow. The execution follows below process that transforms YAML configurations into source files and build metadata:

1. **Board Directory Scanning**: Discover boards in default, customer, and component directories
2. **Board Selection**: Read board selection from sdkconfig or command‑line arguments
3. **Configuration File Discovery**: Locate `board_peripherals.yaml` and `board_devices.yaml` for the selected board
4. **Peripheral Processing**: Parse peripheral configurations and generate peripheral C structures/handles
5. **Device Processing**: Parse device configurations, resolve dependencies, and generate device C structures/handles
6. **Configuration Validation**: Validate SoC capabilities, hardware limits, IO validity, and IO conflicts for the selected board configuration
7. **Kconfig Generation**: Generate static capability symbols in `gen_codes/Kconfig.in` and current-board symbols in `components/gen_bmgr_codes/Kconfig.projbuild`
8. **Board SDKconfig Handling**: When needed, validate preserved sdkconfig consistency and generate `components/gen_bmgr_codes/board_manager.defaults`
9. **Generated Component Setup**: Write board information, unified board metadata, and generated component files under `components/gen_bmgr_codes/`

**⚠️ Important**: When switching boards, the script automatically backs up and deletes the existing `sdkconfig` file during environment cleanup. This prevents residual configurations from the old board (for example, a different chip's `CONFIG_IDF_TARGET` or stale board symbols) from affecting the new board. The backup file is `components/gen_bmgr_codes/sdkconfig.bmgr_board.old`.

### `SDKCONFIG_DEFAULTS` Precedence

To ensure the selected board's defaults take effect while still allowing project, environment, and command-line overrides, when the project has no `sdkconfig`, BMGR assembles `SDKCONFIG_DEFAULTS` for `idf.py build`, `idf.py menuconfig`, and `idf.py reconfigure` in the following default order (later entries take precedence):

1. Project `sdkconfig.defaults` (lowest)
2. `components/gen_bmgr_codes/board_manager.defaults` (board-level defaults, including amend)
3. Project-root `board_manager.defaults.<board_name>` (if present)
4. Environment `SDKCONFIG_DEFAULTS`
5. Explicit `-D SDKCONFIG_DEFAULTS` (highest)

`board_manager.defaults.<board_name>` is an optional project-level per-board defaults file. When one project targets multiple boards and needs board-specific Kconfig defaults without modifying the board package or creating an amend, place this file in the project root using the exact selected board name as the suffix (for example, `board_manager.defaults.esp32_s3_korvo_2_3`).

When passing custom defaults through `-D SDKCONFIG_DEFAULTS` (or the environment variable), list all required files in the desired order, or pass only the extra override files:

- If `board_manager.defaults` and `board_manager.defaults.<board_name>` are omitted, or only `sdkconfig.defaults` appears at the front in the default order (for example, `-D SDKCONFIG_DEFAULTS="sdkconfig.defaults;sdkconfig.ci"`), BMGR inserts the board defaults in the default order above so `sdkconfig.defaults` does not override board settings.
- If you specify another order in `-D SDKCONFIG_DEFAULTS` (for example, placing `board_manager.defaults` before `sdkconfig.defaults`, or listing `board_manager.defaults.<board_name>` explicitly), BMGR preserves the order in `-D` without reordering it.

With an existing `sdkconfig`, regular builds only warn about inconsistencies without modifying `sdkconfig`. Reselecting the same board with `idf.py bmgr -b <board>` updates the board selection and device/peripheral capability symbols using the precedence above (reusing the explicit defaults cached in the current build directory when `-D SDKCONFIG_DEFAULTS` is omitted) while preserving other settings.

## Custom Board

`esp_board_manager` supports modular customization of your own development board. For specific usage methods, please refer to: [Creating a Board Guide](https://docs.espressif.com/projects/esp-board-manager/en/latest/create-board/index.html)

`esp_board_manager` provides the online configuration tool [ESP Board Manager Online Configurator](https://board-manager.espressif.com/en/configurator), which allows you to create board configurations and export board configuration files directly in your browser. For details, see [Create a Board Using the Web Tool](https://docs.espressif.com/projects/esp-board-manager/en/latest/create-board/web-create.html).

## Configuration Extensions and Runtime Overrides

BMGR supports the following configuration mechanisms:

- **Project-level per-board defaults (`board_manager.defaults.<board_name>`)**: place a board-specific `sdkconfig` defaults file in the project root when you only need to override Kconfig defaults for one board without modifying the board package or writing an amend.
- **Generation-time configuration extensions (amend)**: use `apply:` to merge configuration fragments, override existing fields, add devices or peripherals, and include sources and build configuration. Amend supports project customization, sub-board adaptation, and reuse of functional modules across boards. The merged result is determined during generation.
- **Multi-revision configuration (board revisions)**: use `board_revisions:` to generate the base configuration and revision-specific differences so they coexist in one firmware image. Board code selects and applies a revision at runtime.
- **Runtime overrides**: use `override_config` / `set_ops` to override existing resource config/ops. Writable descriptor tables can maintain runtime resource nodes.

See [Configuration Extensions and Runtime Overrides](https://docs.espressif.com/projects/esp-board-manager/en/latest/programming-guide/config-overrides.html) for mechanism selection and usage scenarios.

### Runtime Override Layers

Effective device and peripheral config / ops use the priority **YAML-generated configuration < BOARD < APP**:

- **APP** calls `override_config` / `set_ops` / `restore_config` / `restore_ops` explicitly.
- **BOARD** comes from override APIs called by a board `esp_board_runtime_pre_init()` strong definition; the manager runs that hook automatically during the first prepare. The hook can apply overrides and initialize resources as needed. If it returns an error, it must deinitialize any hardware resources it created first. One strong definition per final app; two fail at link. Prepare / init must run from a FreeRTOS task.
- Multi-revision configuration `board_revisions` defines revision differences at generation time. At runtime, the hook calls generated `gen_board_revision_apply_<name>()` to update the base descriptor tables; this is not a BOARD override. If a revision is declared but not applied, BMGR continues to use the base configuration. `<name>` is the revision key under `board_revisions`.
- `override_config` is a top-level `memcpy`; nested pointers still alias caller memory. Copy the current descriptor config, change fields, then override.
- `deinit` does not clear BOARD or APP overrides. `restore_config` / `restore_ops` clear the corresponding APP override and fall back to a BOARD override or the current descriptor config, and to matching type/role operations respectively. Restore does not undo a revision apply or descriptor edits. BOARD overrides are cleared on hook rollback only when they are not used by active resources.
- While `ref_count != 0`, further override / set_ops / restore on that name returns `ESP_ERR_INVALID_STATE`. Before init, repeats replace. After deinit to 0, edits are allowed again.
- Legacy / deprecated APIs: `esp_board_periph_init_custom` and `esp_board_manager_register_device_handle`. Use `set_ops` / the board pre-init hook for supported customization.

Full details: [Runtime Lifecycle](https://docs.espressif.com/projects/esp-board-manager/en/latest/programming-guide/runtime-lifecycle.html) and [Advanced Runtime](https://docs.espressif.com/projects/esp-board-manager/en/latest/programming-guide/advanced-runtime.html).

## Roadmap

Future development plans for ESP Board Manager (prioritized from high to low):

- **Support More Peripherals and Devices**: Add more peripherals, devices, and boards
- **Web Visual Configuration**: Combine with large models to achieve visual and intelligent board configuration through web interface
- **Documentation Enhancement**: Add more documentation, such as establishing clear rules to facilitate customer addition of peripherals and devices
- **Enhanced Validation**: Comprehensive YAML format checking, schema validation, input validation, and enhanced rule validation
- **Enhanced Data Structure**: Enhance data or YAML structure to improve performance
- **Version management**: Board-level and device/peripheral-level version management
- **Plugin Architecture**: Extensible plugin system for custom device and peripheral support

## AI Skills

To make ESP Board Manager easier to use, the repository provides optional AI Skills under [`tools/AI_SKILLS`](tools/AI_SKILLS). These Skills are task workflows for AI coding assistants. They help an AI assistant understand Board Manager configuration rules and assist with usage guidance, board adaptation, migration, troubleshooting, and other repetitive tasks in a more consistent way.

AI Skills are not required to use Board Manager, and they do not replace the commands or configuration guidance in this README. Read the related documentation first to understand the migration goal and validation steps; if you want an AI assistant to perform or review the work, provide the corresponding Skill to your AI tool.

Available Skills:

- [`lcd-touch-i2c-migration`](tools/AI_SKILLS/lcd_touch_i2c_migration/SKILL.md): Helps migrate legacy `dev_lcd_touch_i2c` / `type: lcd_touch_i2c` configurations to generic `dev_lcd_touch` / `type: lcd_touch` + `sub_type: i2c`. See [Migrating `dev_lcd_touch_i2c` to `dev_lcd_touch`](https://docs.espressif.com/projects/esp-board-manager/en/latest/migration/migrate-to-0.6.html) for the migration guide.

## Troubleshooting

### Cannot Find `esp_board_manager` Path

1. Check the `esp_board_manager` dependency in your project's main `idf_component.yml`
2. After adding the `esp_board_manager` dependency, run `idf.py menuconfig` or `idf.py build`. These commands will download `esp_board_manager` to `YOUR_PROJECT_ROOT_PATH/managed_components/`

### `idf.py bmgr` or `idf.py gen-bmgr-config` Command Not Found

If neither action is recognized:

1. Check that `IDF_EXTRA_ACTIONS_PATH` is set correctly (ESP-IDF before v6.0)
2. Restart your terminal session
3. On ESP-IDF v6.0+, ensure `esp_board_manager` is visible to the project so `idf_ext.py` is discovered

### Manually Set `IDF_EXTRA_ACTIONS_PATH`

If `esp-bmgr-assist` is not installed, or you want to bypass automatic discovery for troubleshooting, you can set `IDF_EXTRA_ACTIONS_PATH` manually:

**For a component downloaded from the registry:**

**Ubuntu and Mac:**

```bash
export IDF_EXTRA_ACTIONS_PATH=YOUR_PROJECT_ROOT_PATH/managed_components/espressif__esp_board_manager
```

**Windows PowerShell:**

```powershell
$env:IDF_EXTRA_ACTIONS_PATH = "YOUR_PROJECT_ROOT_PATH/managed_components/espressif__esp_board_manager"
```

**Windows Command Prompt (CMD):**

```cmd
set IDF_EXTRA_ACTIONS_PATH=YOUR_PROJECT_ROOT_PATH/managed_components/espressif__esp_board_manager
```

**For a local component:**

**Ubuntu and Mac:**

```bash
export IDF_EXTRA_ACTIONS_PATH=/PATH/TO/YOUR_PATH/esp_board_manager
```

**Windows PowerShell:**

```powershell
$env:IDF_EXTRA_ACTIONS_PATH = "/PATH/TO/YOUR_PATH/esp_board_manager"
```

**Windows Command Prompt (CMD):**

```cmd
set IDF_EXTRA_ACTIONS_PATH=/PATH/TO/YOUR_PATH/esp_board_manager
```

### CMake or compile errors (missing `gen_bmgr_codes`)

If the build fails because generated files under `components/gen_bmgr_codes` are missing or stale, run `idf.py bmgr -b YOUR_BOARD` (or `idf.py gen-bmgr-config -b YOUR_BOARD`). The IDF extension does not print a dedicated warning before CMake for missing files.

### SoC Capability Validation Failed

If `idf.py bmgr -b YOUR_BOARD` reports `SoC capability validation failed`, check whether the selected board configuration matches the chip in `board_info.yaml`. Typical causes include using a device or peripheral unsupported by the chip, exceeding an SoC hardware limit such as I2C/I2S instance count, or assigning a GPIO outside the valid range.

To investigate, compare the board YAML with the selected chip capability catalog under `private_inc/soc_capability_catalog/`, or verify the corresponding ESP-IDF `soc_caps.h` macros. If the board configuration intentionally uses hardware capability that is not modeled yet, or the error has been confirmed as a false positive, temporarily skip this validation with:

```bash
idf.py bmgr -b YOUR_BOARD --skip-soc-capability-check
```

Or set the environment variable:

```bash
export ESP_BOARD_MANAGER_SKIP_SOC_CAPABILITY_CHECK=1
```

### `undefined reference to 'g_esp_board_*'` (e.g. `g_esp_board_devices`, `g_esp_board_device_handles`, `g_esp_board_peripherals`)

1. Ensure `idf.py bmgr -b YOUR_BOARD` (legacy: `idf.py gen-bmgr-config -b YOUR_BOARD`) **completed successfully** and `components/gen_bmgr_codes` is **complete**: besides generated `.c` / `.h` files, you must have **`CMakeLists.txt`** (and the usual `idf_component.yml`, `board_manager.defaults`, etc.). If the folder only has partial `.c` files or no `CMakeLists.txt`, ESP-IDF will not register it as a component, those sources are not compiled, and you still get the same undefined references at link time.
2. Check whether the project is using a minimal or trimmed build configuration, such as `idf_build_set_property(MINIMAL_BUILD ON)` or `set(COMPONENTS main)`. The former keeps only the minimal set of common components, while the latter builds only the explicitly listed components and their dependencies. In either case, if `gen_bmgr_codes` is not explicitly included in the build scope, the generated board code may be excluded from compilation, which can lead to undefined references such as `g_esp_board_*` at link time.

### Switching Development Boards

**Important:** When switching boards, the script automatically:

1. Backs up `sdkconfig` to `components/gen_bmgr_codes/sdkconfig.bmgr_board.old` and removes the original to prevent residual configurations from the old board (e.g., different chip's `CONFIG_IDF_TARGET`, different board's device settings) from affecting the new board
2. Generates `board_manager.defaults` file with board-specific configurations from `boards/<board_name>/sdkconfig.defaults.board`

For how defaults files are ordered during a build, see [`SDKCONFIG_DEFAULTS` Precedence](#sdkconfig_defaults-precedence).

Always use `idf.py bmgr -b` or `idf.py gen-bmgr-config -b` (or `python gen_bmgr_config_codes.py`) for board switching. Using `idf.py menuconfig` may cause dependency errors.

### Dependency Issues with Some Components

If you encounter the following errors when running `idf.py set-target xxx`, `idf.py menuconfig`, or `idf.py reconfigure`:

```bash
ERROR: Because project depends on xxxxx which
doesn't match any versions, version solving failed.
```

Or similar errors:

```bash
Failed to resolve component 'esp_board_manager' required by component
  'gen_bmgr_codes': unknown name.
```

This may be caused by leftover generated files from the board manager that were not cleared. **You can clean the generated files using `idf.py bmgr -x` or `idf.py gen-bmgr-config -x` (or `python gen_bmgr_config_codes.py -x`)** to delete generated `.c/.h` files, reset generated `CMakeLists.txt` / `idf_component.yml`, and remove `board_manager.defaults`.

## License

This project is licensed under the Modified MIT License - see the [LICENSE](./LICENSE) file for details.
