# Play Embedded WAV Music

- [中文版](./README_CN.md)
- Example difficulty: ⭐

## Example Brief

- This example plays a WAV file bundled with the firmware from flash, without using a microSD card or network.
- Technically it demonstrates `esp_board_manager` device initialization for the audio DAC, retrieval of `dev_audio_codec_handles_t`, and playback through `esp_codec_dev` (open, set volume, write). Audio is linked via CMake `EMBED_FILES`.

### Typical Scenarios

- Firmware-included prompt tones, boot jingles, or small demonstration clips where no external storage is required.

### Prerequisites

The WAV file is built into the application using ESP-IDF [embedded binary data](https://docs.espressif.com/projects/esp-idf/en/latest/esp32s3/api-guides/build-system.html#cmake-embed-data). Use a PCM WAV file with a 44-byte header. Place your file under `main/audio_files/` (default: `test.wav`) and ensure `main/CMakeLists.txt` lists it in `EMBED_FILES`. The C symbols are `_binary_<name>_start` / `_binary_<name>_end` (object name derived from the file path).

### Run Flow

`app_main` initializes the DAC via the board manager, opens the codec with parameters parsed from the WAV header in flash, passes the data stream through `esp_codec_dev_write` for output, then deinitializes the device.

### File Structure

```
├── main
│   ├── audio_files              Place test.wav (or your WAV) here
│   ├── CMakeLists.txt           EMBED_FILES for WAV
│   ├── idf_component.yml
│   └── play_embed_music.c
├── CMakeLists.txt               Project: bmgr_play_embed_music
├── partitions.csv
├── sdkconfig.defaults
├── sdkconfig.defaults.esp32
├── sdkconfig.defaults.esp32s3
├── sdkconfig.defaults.esp32p4
├── README.md
└── README_CN.md
```

## Environment Setup

### Default IDF Branch

This example supports IDF release/v5.4 (>= v5.4.4), release/v5.5 (>= v5.5.3), and release/v6.0 and later.

### Hardware Required

- Speaker as required by the board.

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

Open the downloaded `play_embed_music` project directory. For a repository checkout, run `cd esp_board_manager/examples/play_embed_music` from the repository root.

### Build and Flash Commands

Run `idf.py bmgr -l` to list available boards. Choose a board with an audio DAC and a connected speaker. The following command selects `esp32_s3_korvo_2_3`.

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

After flashing, listen for one complete playback of the embedded `test.wav` through the speaker. Check the serial monitor for playback and device cleanup errors.

### Expected Log Messages

Expect the following messages for the bundled `test.wav`. The example reports completion after writing all samples and successfully releasing the DAC.

```text
BMGR_EMBED_MUSIC: Playing embedded music
BMGR_EMBED_MUSIC: WAV file info: 16000 Hz, 1 channel, 16 bits
BMGR_EMBED_MUSIC: Embedded WAV file playback completed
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

### Embedded WAV missing or build error

Ensure `main/audio_files/test.wav` exists and `main/CMakeLists.txt` contains `EMBED_FILES` for that path.
