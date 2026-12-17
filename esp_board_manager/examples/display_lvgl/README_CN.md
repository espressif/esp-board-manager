# 驱动屏幕显示 LVGL

- [English](./README.md)

## 例程简介

本例程介绍了如何使用 `esp_board_manager` 初始化屏幕，获取设备的句柄，并结合 `esp_lvgl_adapter` 组件在开发板上运行 LVGL 测试 UI 的例子。

LVGL 绘制局部更新区域前，例程根据生成的 LCD 配置中的 `area_align_x` 和 `area_align_y` 对齐该区域。`te_gpio_num` 记录面板防撕裂（TE）信号的接线。TE 同步由应用另行配置。

## 环境配置

### ESP-IDF 版本要求

本例程支持 ESP-IDF v5.5.3 及以上的 v5.5 版本，以及 v6.0 和更新版本。ESP-IDF v5.4 无法满足 `esp_lvgl_adapter` 的依赖要求。

在 ESP-IDF v5.5.3 或 v5.5.4 上，组件管理器可选择 `esp_lvgl_adapter` 0.7.0。若工程固定使用 0.7.1 至 0.8.0 之间的版本，则需使用 ESP-IDF v5.5.5 或更高版本。

### 硬件要求

- LCD
- 可选：LCD Touch，LEDC 背光控制

## 编译和下载

### 编译准备

编译本例程前需要先确保已配置 ESP-IDF ，如果已配置可跳过，未配置需要先在 ESP-IDF 根目录运行下面脚本设置编译环境，有关配置和使用 ESP-IDF 完整步骤，请参阅 [《ESP-IDF 编程指南》](https://docs.espressif.com/projects/esp-idf/zh_CN/latest/esp32s3/index.html)：

```shell
./install.sh
. ./export.sh
```

本示例使用 [ESP Board Manager](https://github.com/espressif/esp-board-manager) 管理板级资源。推荐安装辅助工具 [`esp-bmgr-assist`](https://pypi.org/project/esp-bmgr-assist/) 作为默认入口。

在已激活的 ESP-IDF Python 环境下安装（同一环境只需安装一次）：

```bash
pip install esp-bmgr-assist
pip install --upgrade esp-bmgr-assist  # 当提示需要更新时执行此命令
```

进入下载的 `display_lvgl` 工程目录。如果使用仓库源码，从仓库根目录执行 `cd esp_board_manager/examples/display_lvgl`。

### 编译与烧录

运行 `idf.py bmgr -l` 查看可用板卡。选择带 LCD 和触摸输入的板卡。以下命令以 `esp32_s3_korvo_2_3` 为例。

```bash
idf.py bmgr -b esp32_s3_korvo_2_3
```

该板的 BOOT 按键和 LCD 共用 GPIO0。生成时，`[init_skip=true]` 表示 BMGR 跳过该按键 GPIO 的自动初始化。使用 LCD 时，请勿手动启用该按键。

> [!NOTE]
> 如果切换为其他 `esp_board_manager` 支持的开发板，请按相同步骤执行并替换板型名称/索引。
> 自定义开发板请参考 [创建开发板指南](https://docs.espressif.com/projects/esp-board-manager/zh_CN/latest/create-board/index.html)。
> `esp_board_manager` 更多信息请参考 [ESP_BOARD_MANAGER 入门指南](https://github.com/espressif/esp-board-manager/blob/main/esp_board_manager/README_CN.md)

- 编译例程代码

```shell
idf.py build
```

烧录程序并运行 monitor 工具来查看串口输出 (替换 PORT 为端口名称)：

```shell
idf.py -p PORT flash monitor
```

退出调试界面使用 `Ctrl-]`。

## 如何使用例程

### 功能和用法

例程启动后，LCD 依次显示品红、青色、蓝色和白色测试画面。触摸输入可用时，确认每种颜色显示正确，并在三秒内点按 **PASS**。颜色显示异常时点按 **FAIL**。任一画面失败或超时，整组测试都会判为失败。没有触摸输入的开发板上，每个画面都会等待超时。

### 预期日志消息

四种颜色均通过时，串口监视器会显示以下关键消息。

```text
BMGR_DISPLAY_LVGL: Running LVGL Test UI
lvgl_test_ui: Test sequence completed. Result: PASS.
BMGR_DISPLAY_LVGL: Example Finished. Exiting app_main...
```

## 故障排除

### `idf.py bmgr` 命令未找到

- 确认已在当前 ESP-IDF Python 环境中安装 `esp-bmgr-assist`。
- 确认工程 `main/idf_component.yml` 中已包含 `esp_board_manager` 依赖。
- 如果使用旧入口，请确认 `IDF_EXTRA_ACTIONS_PATH` 指向 `esp_board_manager`。

```shell
# Linux / macOS:
echo $IDF_EXTRA_ACTIONS_PATH

# Windows PowerShell:
echo $env:IDF_EXTRA_ACTIONS_PATH

# Windows CMD:
echo %IDF_EXTRA_ACTIONS_PATH%
```
