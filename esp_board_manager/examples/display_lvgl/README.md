# Display LVGL Example

- [中文版](./README_CN.md)

## Example Brief

This example demonstrates how to use the `esp_board_manager` with LVGL on supported development boards. It initializes the board manager, sets up the LVGL adapter, adds the LCD display and touch input (if available), and runs the LVGL test UI.

Before LVGL renders a partial update, the example aligns the area using `area_align_x` and `area_align_y` from the generated LCD configuration. `te_gpio_num` describes the panel's tearing effect (TE) signal wiring. TE synchronization requires separate application setup.

## Environment Setup

### ESP-IDF Requirements

This example supports ESP-IDF v5.5 starting with v5.5.3, and v6.0 or later. ESP-IDF v5.4 does not meet the requirements of `esp_lvgl_adapter`.

On ESP-IDF v5.5.3 and v5.5.4, the Component Manager can select `esp_lvgl_adapter` 0.7.0. Versions 0.7.1 through 0.8.0 require ESP-IDF v5.5.5 or later.

### Hardware Required

- LCD
- Optional: LCD Touch, LEDC brightness control

## Build and Flash

### Build Preparation

Before building this example, make sure ESP-IDF is set up. If it is already configured, you can skip this step; otherwise, run the following scripts in the ESP-IDF root directory to set up the build environment. For the complete steps of configuring and using ESP-IDF, see the [ESP-IDF Programming Guide](https://docs.espressif.com/projects/esp-idf/en/latest/esp32s3/index.html):

```shell
./install.sh
. ./export.sh
```

This example uses [ESP Board Manager](https://github.com/espressif/esp-board-manager) to manage board-level resources. The [`esp-bmgr-assist`](https://pypi.org/project/esp-bmgr-assist/) helper tool is recommended as the default entry point.

Install it in the activated ESP-IDF Python environment (only needed once per environment):

```bash
pip install esp-bmgr-assist
pip install --upgrade esp-bmgr-assist  # run this command when an update is requested
```

Open the downloaded `display_lvgl` project directory. For a repository checkout, run `cd esp_board_manager/examples/display_lvgl` from the repository root.

### Build and Flash Commands

Run `idf.py bmgr -l` to list available boards. Choose a board with an LCD and touch input. The following command selects `esp32_s3_korvo_2_3`.

```bash
idf.py bmgr -b esp32_s3_korvo_2_3
```

The BOOT button and LCD on this board share GPIO0. In the IO conflict warning, `[init_skip=true]` means BMGR skips automatic initialization of the button GPIO. Keep the button disabled while using the LCD.

> [!NOTE]
> To switch to a different board supported by `esp_board_manager`, repeat the same steps with the new board name or index.
> For a custom board, see [Creating a Board Guide](https://docs.espressif.com/projects/esp-board-manager/en/latest/create-board/index.html).
> For more information about `esp_board_manager`, see the [ESP Board Manager Getting Started Guide](https://github.com/espressif/esp-board-manager/blob/main/esp_board_manager/README.md).

- Compile the example code:

```shell
idf.py build
```

Flash the program and run the monitor tool to view serial output (replace PORT with your port name):

```shell
idf.py -p PORT flash monitor
```

To exit the monitor, use `Ctrl-]`.

## How to Use the Example

### Functionality and Usage

After startup, the LCD shows magenta, cyan, blue, and white test screens in order. If touch input is available, check each color and tap **PASS** within three seconds if it appears correctly. Tap **FAIL** if the color is incorrect. If any screen fails or times out, the overall test fails. On boards without touch input, each prompt times out.

### Expected Log Messages

The serial monitor shows the following key messages when all four screens pass.

```text
BMGR_DISPLAY_LVGL: Running LVGL Test UI
lvgl_test_ui: Test sequence completed. Result: PASS.
BMGR_DISPLAY_LVGL: Example Finished. Exiting app_main...
```

## Troubleshooting

### `idf.py bmgr` command not found

- Make sure `esp-bmgr-assist` is installed in the current ESP-IDF Python environment.
- Make sure `main/idf_component.yml` contains the `esp_board_manager` dependency.
- If using the legacy entry point, make sure `IDF_EXTRA_ACTIONS_PATH` points to `esp_board_manager`.

```shell
# Linux / macOS:
echo $IDF_EXTRA_ACTIONS_PATH

# Windows PowerShell:
echo $env:IDF_EXTRA_ACTIONS_PATH

# Windows CMD:
echo %IDF_EXTRA_ACTIONS_PATH%
```
