# 播放嵌入式 WAV 音乐

- [English Version](./README.md)
- 例程难度：⭐

## 例程简介

- 本例程从固件内置 Flash 中的 WAV 数据播放音频，无需 microSD 卡或网络。
- 技术上演示通过 `esp_board_manager` 初始化音频 DAC、获取 `dev_audio_codec_handles_t`，并使用 `esp_codec_dev`（open、音量、write）播放；音频通过 CMake `EMBED_FILES` 嵌入镜像。

### 典型场景

- 开机提示音、小体积演示音频等不依赖外置存储的场景。

### 预备知识

音频文件通过 ESP-IDF [嵌入式二进制](https://docs.espressif.com/projects/esp-idf/zh_CN/latest/esp32s3/api-guides/build-system.html#cmake-embed-data)随固件编译。本例程按 44 字节的标准 PCM WAV 文件头读取音频。将 WAV 放在 `main/audio_files/`（默认 `test.wav`），并在 `main/CMakeLists.txt` 的 `EMBED_FILES` 中注册。C 侧符号为 `_binary_<名称>_start` / `_binary_<名称>_end`（名称由路径规则生成）。

### 运行机制

`app_main` 经板级管理初始化 DAC，根据 Flash 中 WAV 头解析格式并打开 codec，将采样数据通过 `esp_codec_dev_write` 写入，最后释放设备。

### 文件结构

```
├── main
│   ├── audio_files              放置 test.wav 等
│   ├── CMakeLists.txt           EMBED_FILES 嵌入 WAV
│   ├── idf_component.yml
│   └── play_embed_music.c
├── CMakeLists.txt               工程名：bmgr_play_embed_music
├── partitions.csv
├── sdkconfig.defaults
├── sdkconfig.defaults.esp32
├── sdkconfig.defaults.esp32s3
├── sdkconfig.defaults.esp32p4
├── README.md
└── README_CN.md
```

## 环境配置

### 默认 IDF 分支

本例程支持 IDF release/v5.4（>= v5.4.4）、release/v5.5（>= v5.5.3）以及 release/v6.0 及更新分支。

### 硬件要求

- 连接扬声器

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

进入下载的 `play_embed_music` 工程目录。如果使用仓库源码，从仓库根目录执行 `cd esp_board_manager/examples/play_embed_music`。

### 编译与烧录

运行 `idf.py bmgr -l` 查看可用板卡。选择带音频 DAC 并已连接扬声器的板卡。以下命令以 `esp32_s3_korvo_2_3` 为例。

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

烧录后，确认扬声器完整播放一遍内置的 `test.wav`，并查看串口监视器中是否有播放或设备释放错误。

### 预期日志消息

播放随例程提供的 `test.wav` 时，串口监视器应显示以下关键消息。示例在写完全部音频数据且成功释放 DAC 后才打印完成消息。

```text
BMGR_EMBED_MUSIC: Playing embedded music
BMGR_EMBED_MUSIC: WAV file info: 16000 Hz, 1 channel, 16 bits
BMGR_EMBED_MUSIC: Embedded WAV file playback completed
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

### 嵌入式 WAV 缺失或编译失败

确认 `main/audio_files/test.wav` 存在，且 `main/CMakeLists.txt` 中 `EMBED_FILES` 已包含该文件。
