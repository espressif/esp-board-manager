# Changelog

## 1.0.0-beta2

### Bug Fixes

- Kept leading `sdkconfig.defaults` and `components/gen_bmgr_codes/board_manager.defaults` entries at the bottom of `SDKCONFIG_DEFAULTS` when passed via environment or `-D` in that order (as in standard ESP-IDF commands and `idf-build-apps`), preventing them from overriding `board_manager.defaults.<board_name>` or override files such as `sdkconfig.ci`. Custom orderings explicitly written in `-D` are preserved intact.
- Allowed the real BMGR `idf.py` extension to replace `esp-bmgr-assist` placeholder `bmgr` / `gen-bmgr-config` actions instead of skipping registration. This prevents compact `-DSDKCONFIG_DEFAULTS=...` invocations (such as those from `idf-build-apps`) from dropping the BMGR global callback when paired with older `esp-bmgr-assist` installations.

### Modifications

- Moved project-root `board_manager.defaults.<board_name>` ahead of the `SDKCONFIG_DEFAULTS` environment variable (`sdkconfig.defaults` → `board_manager.defaults` → `board_manager.defaults.<board_name>` → environment `SDKCONFIG_DEFAULTS` → `-D SDKCONFIG_DEFAULTS`), aligning environment overrides with standard ESP-IDF builds.

## 1.0.0-beta1

### Features

- Added support for project-root `board_manager.defaults.<board_name>` files. When `idf.py` creates `sdkconfig` for the selected board, this file takes precedence over generated and environment defaults. Explicit `-D SDKCONFIG_DEFAULTS` entries have the highest priority.
- Added optional `mic_coord` to `audio_codec` capture devices. Each position is specified in meters and associated with a one-based `adc_cfg.label` entry. Applications can read the coordinates through `esp_board_manager_get_device_config()` and match them to the codec's PCM channel layout.
- Added `--gen-defines` to generate `gen_board_device_defines.h` with compile-time macros for device presence and selected parameters. Only devices and parameter values common to the base board and every revision are exported.
- Added optional `x_gap` and `y_gap` to `display_lcd` for panels whose visible area starts at an offset in display memory. Specify the offsets in pixels for the configured orientation. If both values are zero or omitted, BMGR preserves the panel factory's settings.
- Added optional `area_align_x`, `area_align_y`, and `te_gpio_num` fields to `display_lcd` for partial-refresh alignment and TE signal wiring. The LVGL example and test app apply the configured alignment before rendering. Regenerate board configurations with `idf.py bmgr -b <board>` and rebuild after upgrading.

### Bug Fixes

- Switching boards now preserves `CMakeCache.txt` so `idf.py fullclean` and `idf.py set-target` still work. BMGR stops builds that would reuse a build directory configured for a different chip.
- DSI displays now honor `mirror_x`, `mirror_y`, and `swap_xy` when supported by the panel driver. The LVGL example leaves DSI orientation to the panel driver to avoid applying a second rotation.
- On ESP-IDF 6.1 and later, releasing the last reference to a native GPIO output clears the reservation acquired during initialization. The pin keeps its current output level, direction and pulls.
- When a local board package override applies, board discovery and automatic amendments skip the managed copy of that component. Boards with the same name from other sources remain available.
- The test console now reports `FAIL` for `fs.fat` when device initialization, file verification, directory listing or device cleanup fails. The test uses the configured FAT mount point.
- When reselecting a board, BMGR respects target-specific defaults such as `sdkconfig.defaults.esp32s3` and explicit `-D SDKCONFIG_DEFAULTS` paths cached in the selected build directory.
- When switching boards, a previous build target no longer hides local board packages for the new chip. Explicit target constraints still apply. A short override name also works with the matching fully qualified board selector.
- If a device or peripheral fails during final cleanup, BMGR reports the error and blocks further use of that instance until restart. Discard borrowed handles when cleanup starts. A dependency check that rejects deinitialization before cleanup leaves the instance usable.
- Device adapters now propagate driver-delete and peripheral-release errors during cleanup, including FAT SDMMC/SPI unmount failures and I2S channel deletion failures. Incomplete I2S cleanup prevents new channel initialization on the same port until restart.
- If automatic power-on fails, rollback succeeds and the driver starts, subsequent init calls retry power-on until it succeeds. After a successful explicit power-off, the next init requests power again unless the application has already restored it.
- Shared power controllers stay active until their last user releases them. A device that lists the same controller in `power_ctrl_device` and `depends_on` now holds a single reference, regardless of initialization and cleanup order.
- For `gpio_expander`, read `expander_handle` from the returned `dev_gpio_expander_handles_t *` before calling the IO expander driver. The original single-pointer layout remains readable by older board packages.
- GPIO expander configuration now rejects invalid I2C write addresses, duplicate or conflicting pins, and missing or invalid output values. Provide one level per output pin and, when specified, one mode per output pin.

### Modifications

- Raised the minimum `esp_boards` version to `1.0.0-beta1`.

## 0.7.6

### Features

- Added optional `init_level` (`-1`, `0`, or `1`) to `gpio_ctrl`: in YAML, omitted or `-1` initializes at `active_level`, while `0` or `1` selects the initial output independently of the active and inactive levels. Regenerate board configurations with `idf.py bmgr -b <board>` and rebuild after upgrading. Handwritten C configurations must explicitly set `init_level`; use `-1` to preserve initialization at `active_level`.
- Added the `touch.multitouch` test-console case to verify native contact IDs through simultaneous touches, partial release, and full release. Boards with a display also show contact positions, IDs, and movement trails. Unusable reports are skipped without treating them as releases.

### Bug Fixes

- Keep the final completed camera frame out of the capture queue while saving it, support native RGB565 big-endian JPEG input, and report JPEG encoding or file-write failures to the camera test case. Saved filenames now include the resolution and pixel format.
- Handle `ESP_ERR_NOT_FINISHED` in the `lcd.lvgl` test's LVGL 9 touch callback without aborting or generating a false release; other acquisition errors fail the case after cleanup.
- Fix SPI LCD test cleanup by draining queued transfers before removing display callbacks, and wait for LVGL 9 task shutdown before the next case reuses display resources.

### Modifications

- Raised the minimum `esp_boards` version to `0.7.3` and the test application's `esp_lcd_touch` version to `1.2.0`.
- Corrected component README links and clarified the board pre-init hook contract and the API for explicit runtime preparation.

## 0.7.5

### Features

- Added the `ethernet` device with `emac_rmii` and `emac_rgmii` subtypes. The subtype determines the MAC-PHY interface. RGMII requires ESP-IDF v6.1 or later and a SoC with gigabit EMAC support. Applications are responsible for driver start/stop and network resource management.
- Added support for Ethernet chip extensions discovered from the selected board's `ethernet_extra/` directory or explicitly applied amend modules. Each chip plugin defines vendor-configuration types and required C source files. Known PHY driver dependencies are added automatically; custom dependencies are declared in device YAML. Runtime PHY operations are registered through `ESP_BOARD_ETHERNET_PHY_REGISTER`. A custom PHY test fixture covers board selection, code generation, local driver dependencies, and compilation in the test-app CI matrix.
- Added optional GPIO API mapping for IO expanders, including mapped GPIO peripheral validation and codec PA bindings. Mapping requires the GPIO wrapper to be enabled.
- Added test-console Ethernet handle/link/network cases, native and expander IO controls, and button monitoring by device name or across all configured buttons.

### Modifications

- Raised the minimum `esp_boards` version to `0.7.1` and `esp_io_expander` to `1.2.1`.
- Documented standalone board-pack discovery and dependencies in the repository and component READMEs.

### Bug Fixes

- Reject audio codec PA/reset GPIO numbers outside the signed 16-bit port range before generating C configurations.
- Generate a null vendor-configuration pointer for LCD panels when `vendor_config` is omitted, null, empty, `auto`, or `NULL`, instead of passing a string to the panel driver.
- Allow mapped GPIO peripheral numbers above 63 without generating an invalid pin mask. Virtual GPIO peripheral initialization delegates pin configuration and the initial level to the IO expander.
- Run board preparation before bulk device/peripheral initialization traverses runtime descriptors.
- Handle an empty shared peripheral-ops table during lookup, and include the boolean definitions used by generated peripheral configurations.
- Preserve configuration, dependencies, power, and handles when device cleanup fails, including IO-expander mapping and custom power-controller cleanup. Ordinary init failures remain the initializer's rollback responsibility; resources left by failed initialization or preparation require a restart.
- Serialize button-test callback registration and removal with timer event dispatch, wait for active callbacks before cleanup, and preserve existing application callbacks.
- Expand mono WAV samples to both channels when the test application's standard I2S output is configured for stereo.

## 0.7.4

### Features

- Added per-name peripheral and device runtime configuration overrides with APP > BOARD > YAML priority, `esp_board_periph_set_ops` / `esp_board_device_set_ops`, and the board `esp_board_runtime_pre_init` hook. Configuration and operation overrides are tracked independently; runtime lookups and device initialization protect configuration lifetime against concurrent override/restore calls.
- Added the runtime prepare state machine for board pre-initialization. Prepare serializes the hook, supports owner-task reentry, validates descriptor/handle/ops topology, and rolls back table and link changes and unused BOARD-layer overrides on failure. Existing legacy handle registrations remain supported without counting them against descriptor capacity.
- Added writable runtime descriptor tables and C-defined runtime nodes. `idf.py bmgr --writable` generates writable device/peripheral descriptor tables; configure sufficient table capacity when board or application code adds nodes before initialization.
- Added board hardware revisions through `board_revisions` in a board-level `board_amend.yaml`. Revision YAML uses `unused` to mark resources not used by a hardware version and retains `init_skip` for skipping automatic initialization. Revision YAML overlays generate revision-specific configurations and apply APIs for runtime selection, preserve base and revision-specific peripheral type/role handles, and size descriptor capacity for all revision views. Explicit revision dependencies are included in the generated component manifest, with conflicting constraints rejected during generation.
- Added `init_skip` for peripherals. When `true`, `esp_board_periph_init_all()` skips that peripheral; `esp_board_periph_init()` and devices that reference it can still initialize it later.
- Added an optional filter to `idf.py bmgr -l` / `python gen_bmgr_config_codes.py -l` by chip or board-component name. Filtered rows retain global board indices, and chained `idf.py` actions remain available after the list command.

### Modifications

- Raised the minimum `esp_codec_dev` version to `2.0.0-beta4` and passed optional audio codec interrupt configuration through to the codec driver; an unset IRQ pin now defaults to `-1`.
- Same-named boards remain visible in `idf.py bmgr -l`; a bare board name selects the highest scan-priority match, including explicitly supplied customer paths. Customer boards are grouped by `-c` root in the list output.
- Reduced default board-scan logs: INFO keeps the count, selected board, and warnings; per-directory scan traces and the full board-name dump are debug-only.
- Deprecated `esp_board_periph_init_custom` and `esp_board_manager_register_device_handle` while preserving their existing ABI. Use `set_ops` / the board pre-init hook for customization; new devices require matching descriptor and handle nodes. Each legacy API emits one `ESP_LOGW` by default; define `ESP_BOARD_LEGACY_API_WARN=0` to disable these warnings.
- Aligned assist placeholder CLI options with the board-manager command, including `--writable`.
- Runtime configuration overrides are rejected after the corresponding resource is initialized; BOARD-layer changes during prepare are restricted to the prepare owner. Hooks must release hardware resources they created before returning an error; configuration-size mismatches are rejected at resource initialization.

### Bug Fixes

- Fixed preservation of project sdkconfig when switching between different board directories with the same board name; selection now records and compares board paths.
- Fixed customer-board symlink scanning and amend-manifest warnings.

## 0.7.3~1

### Bug Fixes

- **Audio codec (`dev_audio_codec`)**: Generated device config now includes ``driver/i2c_master.h`` so ``I2C_NUM_*`` is defined on boards that have a codec but no LCD/touch.
- **LittleFS (`dev_littlefs`)**: The public handle header now includes ``sdmmc_cmd.h`` so ``sdmmc_card_t`` / ``sdmmc_host_t`` are visible on chips without ``SOC_SDMMC_HOST_SUPPORTED``. Flash-only LittleFS boards such as ESP32-C3 no longer fail to compile.
- **ADC (`periph_adc`)**: Oneshot ``clk_src`` now defaults to ``0`` so the driver selects the chip default. Copying ``ADC_RTC_CLK_SRC_*`` onto chips that only provide ``ADC_DIGI_CLK_SRC_*`` no longer fails to compile. ``ADC_RTC_CLK_SRC_*`` and ``ADC_DIGI_CLK_SRC_*`` remain accepted.

### Modifications

- Added synthetic coverage boards (``esp32_coverage``, ``esp32s3_coverage``, ``esp32c3_coverage``, ``esp32p4_coverage``, ``esp32s31_coverage``) to the test-app CI matrix.

## 0.7.3

### Modifications

- Documented ESP-IDF support is now ``release/v5.4`` (minimum ``v5.4.4``), ``release/v5.5`` (minimum ``v5.5.3``), and ``release/v6.0`` and later.
- CI now builds S3/P4 test apps on ``espressif/idf`` tags ``v5.4.4``, ``v5.5.5``, ``v6.0.3``, ``v6.1``, and ``latest``. ESP32-S31 is built on ``v6.1`` and ``latest``.
- Board reference pages copied from esp-dev-kits now keep a short BMGR stub (sidebar entry, capabilities, and YAML path) and link to the official hardware user guide instead of duplicating the full text.
- The board catalog sidebar now groups development boards by chip.
- YAML IDF enumerator parsing now uses per-parser known lists (union of ESP-IDF v5.4, v5.5, v6.0, v6.1, and master names for that field) plus prefix passthrough via `resolve_idf_macro`. Names already in the local list are emitted silently; unknown names that still match the field prefix (for example `I2S_CLK_SRC_*`) warn and are written literally; values without the prefix fail `idf.py bmgr`. `mclk_multiple` still emits unknown positive integers as integers instead of inventing undefined macros.

### Bug Fixes

- **Camera (`dev_camera`)**: Last-ref deinit now propagates `esp_video` failure instead of returning success. DVP/CSI/SPI subtypes keep the device handle and BMGR-owned I2C/LDO/XCLK references until video deinit succeeds, so callers such as expansion-slot recovery do not release still-owned pins.
- **I2S (`periph_i2s`)**: `mclk_multiple` values without a matching `I2S_MCLK_MULTIPLE_*` macro are now emitted as integers instead of inventing undefined macros such as `I2S_MCLK_MULTIPLE_960`.
- **Peripheral lifecycle (`esp_board_periph`)**: Failed peripheral deinit now restores its reference count and retains the handle when the registered deinit callback fails.
- **UART/SPI/GPIO/LEDC peripherals**: Initialization now rolls back resources acquired by a failed operation; LEDC deinitializes each channel before releasing its shared timer.
- **I2S (`periph_i2s`)**: Runtime initialization now checks each `init`/`enable` result immediately so a TX clock-helper failure cannot be overwritten by a later RX success.
- **ADC/DAC/RMT/MCPWM peripherals**: Failed driver delete/deinit operations now retain their wrappers so callers can retry cleanup safely.
- **GPIO/LEDC controls and audio codec**: Failed device initialization releases acquired control references; custom power control always releases its references; codec auxiliary GPIO ownership is recorded before reset.
- **Button/FAT/custom devices**: Device deinitialization now propagates subtype errors instead of reporting success after failed cleanup.

## 0.7.2

### Features

- Added the `knob` device with the `gpio` sub-type. GPIO quadrature encoders can use either the standard GPIO backend or the RTC GPIO backend through `use_rtc`; the native `knob_handle_t` is available from the Board Manager device handle.

### Bug Fixes

- Fixed LCD test lifecycle handling so it does not reuse an invalid LEDC handle.
- Added the portable ADC channel-count fallback required by current ESP-IDF SoC headers.

### Modifications

- Added I80 LCD and LED-strip GPIO fields to generated board metadata.

## 0.7.1

### Features

- Added role-specific peripheral selectors for supported device bindings, such as `i2c_name`, `spi_name`, `gpio_name`, `pa_name`, and `reset_name`. Legacy string and `name` references remain supported with compatibility warnings, while invalid roles and referenced peripheral types are rejected during parsing.
- Added `dev_display_lcd` `frame_format` generation for application consumers. The format is derived from the LCD configuration or can be explicitly set to `RGB565_LE`, `RGB565_BE`, `BGR888`, or `RGB888`.

### Modifications

- Updated LCD test applications to select byte swapping and image-conversion output from the generated `frame_format` instead of relying on panel-driver-specific byte-order assumptions.

## 0.7.0

### Features

- Migrated `dev_audio_codec` to `espressif/esp_codec_dev` `^2.0.0-beta1`. Audio codec YAML now exposes the 2.0 initialization groups `sys_cfg`, `adc_cfg`, and `dac_cfg`; PA and reset GPIO controls are configured through peripheral references. See `docs/codec_dev_2_0_migration.md` for legacy YAML and runtime-setting migration details.

## 0.6.1

### Features

- Added a `custom` sub-type for the `power_ctrl` device, for boards that need a PMIC, IO expander, multiple power rails, or a specific power-up sequence. Board code registers `dev_power_ctrl_custom_ops_t` (`init`/`deinit`/`set_power`) under the `power_ctrl` device's own name via `DEVICE_EXTRA_FUNC_REGISTER`; the framework references/unreferences any peripherals declared under `peripherals:` around the controller's lifecycle, and forwards an optional strongly-typed `config:` block as `sub_cfg.custom.user_cfg`. New Kconfig option: `ESP_BOARD_DEV_POWER_CTRL_SUB_CUSTOM_SUPPORT`.

### Bug Fixes

- Fixed `dev_audio_codec` never applying the configured I2C `frequency` to the codec control interface (`i2c_cfg.clock_speed_hz` was parsed from YAML but never assigned). As part of this fix, the default `frequency` for the codec's I2C peripheral entry was lowered from `400000` to `100000` Hz.
- Fixed `periph_i2s` shared full-duplex channel bookkeeping: TX and RX ownership are now tracked independently, so a TX channel kept enabled purely as an RX clock helper (STD/TDM full-duplex) is only torn down once no consumer still owns either direction. `periph_i2s_deinit()` no longer force-deletes a peer channel that another consumer still owns, and now returns an error if the handle it was given is not a currently-owned channel.
- Fixed a resource leak in `esp_board_device_power_ctrl()`: when it auto-initializes a `power_ctrl` device that was not yet initialized, a later failure (sub_type lookup, dispatch function lookup, or the `set_power` call itself) now deinitializes the auto-initialized power control device instead of leaving it and its referenced peripherals dangling.

### Modifications

- `power_ctrl` `custom` sub-type devices now reject a device name that collides with the framework's internal `<sub_type>_power_ctrl` dispatch key (validated at parse time in `dev_power_ctrl.py`).
- The auto-generated custom-device struct header (`gen_board_device_custom.h`) no longer unconditionally includes `dev_custom.h`.
- Bumped the `espressif/esp_codec_dev` dependency to `~1.6`.
- Rewrote the `esp_board_manager` test app (`test_apps/main`) as an interactive console (`bmgr`/`case` commands) backed by a reusable test-case registry, replacing the previous fixed `app_main` test sequence; CI drives it via `bmgr init` followed by `case run-all`.

## 0.6.0~1

### Bug Fixes

- Fixed SoC capability validation for I2S instance limits so input/output entries sharing the same `config.port` are counted as one hardware I2S instance.
- Added `--skip-soc-capability-check` and `ESP_BOARD_MANAGER_SKIP_SOC_CAPABILITY_CHECK=1` to bypass parser-stage SoC capability validation when needed.

## 0.6.0

### ⚠️ Breaking Changes

- **Boards extracted to standalone components.** All built-in board definitions have been removed from `esp_board_manager/boards/` and are now distributed as independent IDF components. Add the relevant component(s) to your project's `idf_component.yml` to continue using them:
  - `espressif/esp_boards` — official Espressif devkits, already included as a default dependency of `esp_board_manager`
  - `espressif/esp_friends_boards` — partner/friend boards (add manually if needed)
  - `espressif/m5stack_boards` — M5Stack boards (add manually if needed)

- **Board names aligned with official Espressif devkit names.** Several boards have been renamed. Update any `-b` argument or hard-coded board name references:

  | Old name | New name | Component |
  |---|---|---|
  | `esp_box_3` | `esp32_s3_box_3` | `esp_boards` |
  | `esp_box_lite` | `esp32_s3_box_lite` | `esp_boards` |
  | `esp32_p4_function_ev` | `esp32_p4_function_ev_board` | `esp_boards` |
  | `esp32_s3_korvo2_v3` | `esp32_s3_korvo_2_3` | `esp_boards` |
  | `esp32_s3_korvo2l` | `esp32_s3_korvo_2l` | `esp_friends_boards` |
  | `esp32_s31_korvo1` | `esp32_s31_korvo_1` | `esp_boards` |
  | `esp_vocat_board_v1_0` | `esp_vocat_1_0` | `esp_boards` |
  | `esp_vocat_board_v1_2` | `esp_vocat_1_2` | `esp_boards` |
  | `lyrat_mini_v1_1` | `esp32_lyrat_mini_1_1` | `esp_boards` |

- **`dual_eyes_board_v1_0` removed.** This internal prototype board definition has been deleted and is not available in any component.

- **`espressif/esp_video` minimum version bumped to `^2.1.0`** (was `^2.0.0`). Projects using the camera device must update their `esp_video` dependency accordingly.

- **Legacy `dev_lcd_touch_i2c` device removed.** The deprecated `dev_lcd_touch_i2c` device (implementation, parser, `dev_lcd_touch_i2c.h` header, and the `CONFIG_ESP_BOARD_DEV_LCD_TOUCH_I2C_SUPPORT` compatibility symbol) has been removed. Use `type: lcd_touch` with `sub_type: i2c`, the `dev_lcd_touch_config_t` / `dev_lcd_touch_handles_t` types, and `CONFIG_ESP_BOARD_DEV_LCD_TOUCH_SUPPORT` / `CONFIG_ESP_BOARD_DEV_LCD_TOUCH_SUB_I2C_SUPPORT` switches. See the [migration guide](https://docs.espressif.com/projects/esp-board-manager/en/latest/migration/migrate-to-0.6.html).

### ⚠️ Important Changes

- **`SDKCONFIG_DEFAULTS` priority changed.** Board-level defaults now always take precedence over the project's `sdkconfig.defaults`; use amend for board-specific sdkconfig overrides. (This reverses the 0.5.15 behavior where project defaults could override ordinary board defaults.). `SDKCONFIG_DEFAULTS` is now ordered: project `sdkconfig.defaults` (lowest) → `board_manager.defaults` → env `SDKCONFIG_DEFAULTS` / `-D SDKCONFIG_DEFAULTS` (highest).
- **Removed the FatalError** that rejected Board Manager managed symbols in project `sdkconfig.defaults`; it is replaced by a non-blocking warning that points to the board's precedence and recommends amend for board-level overrides.
- Added a SoC capability catalog and validation flow. Board generation now selects the matching SoC capability profile by target chip and active ESP-IDF version, then validates device/peripheral availability and SoC-dependent hardware limits before parser dispatch.
- Added bundled SoC capability catalog snapshots for ESP-IDF v5.4, v5.5, v6.0, v6.1, and v6.2. The catalog is generated from ESP-IDF SoC headers and maintained through `esp_board_soc_requirements.yml`.
- Added GPIO validation before writing `gen_board_metadata.yaml`. Extracted GPIOs are checked against the selected chip catalog, invalid SoC GPIOs are rejected, and duplicate GPIO usage is reported as warnings

### Features

- **Camera (`dev_camera`)**: Adapted to `esp_video` per-camera-type init/deinit APIs, so CSI, DVP, and SPI cameras are initialized and deinitialized independently.
- **Auto-amend**: a directory named after the selected board and containing `board_amend.yaml` (discovered under the same scan paths as boards, including `-c` paths, and not itself a full board directory) is applied automatically, so every board can share the same `idf.py bmgr` command. Explicit `-a/--amend` still works and takes the highest precedence. Disable auto-discovery with `ESP_BOARD_MANAGER_DISABLE_AUTO_AMEND=1`.
- **`-c/--customer-path` now accepts multiple semicolon-separated paths** (for example `-c "overlays_a;overlays_b"`); paths are scanned in order and later paths take precedence.

### Bug Fixes

- Corrected the ESP-IDF version requirements for two configuration fields from v6.0 to v6.0.1. These struct members do not exist in the v6.0.0 release and previously caused a compile error (`has no member named 'flags'`) when building against IDF v6.0.0:
  - `periph_dsi` `flags.clock_lane_force_hs` (`esp_lcd_dsi_bus_config_t`)
  - `display_lcd` I80 `bus_config.flags.allow_pd` (`esp_lcd_i80_bus_config_t`)

## 0.5.15

### ⚠️ Important Changes

- Load generated `board_manager.defaults` before project/user defaults when `sdkconfig` is absent, allowing user defaults to override ordinary board defaults while rejecting user defaults that modify Board Manager managed symbols.

### Bug Fixes

- Corrected the ESP-IDF version requirements for several version-specific configuration fields from v6.0 to v6.1:
  - `display_lcd` SPI `io_spi_config.flags.psram_dma_direct`
  - `lcd_touch` I2C `io_i2c_config.transaction_timeout_ms`
  - `periph_spi` `spi_bus_config.dma_burst_size`

### Features

- Updated **M5Stack Tab5** support to handle ST7121 panel/touch variant through runtime probing and board-specific setup.
- Added board support for **ESP32-LyraT V4.3**, including ES8388 audio codec and SD card.

## 0.5.14

### Features

- Added **littlefs** filesystem device (`type: littlefs`) with `flash`, `sdmmc`, and `spi` sub-types
- Added ESP-IDF v6.0 specific configuration fields. They are emitted only when building against IDF v6.0 or later, and a warning is printed (the field ignored) on older IDF versions:
  - `display_lcd` SPI `io_spi_config.flags.psram_dma_direct`
  - `display_lcd` I80 `bus_config.flags.allow_pd`
  - `lcd_touch` I2C `io_i2c_config.transaction_timeout_ms`
  - `periph_dsi` `flags.clock_lane_force_hs`
  - `periph_spi` `spi_bus_config.dma_burst_size`
- The `display_lcd` `parlio` sub-type now validates that the active ESP-IDF is v5.5 or later

### Modifications

- Updated **M5Stack Tab5** defaults with the ESP32-P4 chip revision options (`CONFIG_ESP32P4_SELECTS_REV_LESS_V3`, `CONFIG_ESP32P4_REV_MIN_100`)

## 0.5.13

### Bug Fixes

- Fixed same-named board selection priority after the 0.5.12 board source metadata change. Later scanned sources now override earlier ones again, so `-c/--customer-path` boards correctly take priority over component and built-in boards.

## 0.5.12

### Important Changes

- Board scan/list output now keeps source metadata and groups boards by component/customer source, making managed-component and custom-board results easier to distinguish.

### Features

- Support for `depends_on` device dependency configuration. The `depends_on` field allows you to specify one or more prerequisite devices. During initialization, dependencies are initialized automatically. During de-initialization, shared dependencies are kept alive while active devices still rely on them.
- Built-in device sub-type entries are now registered with `type_sub_type` names through `ESP_BOARD_SUBTYPE_ENTRY_IMPLEMENT`, avoiding collisions between common sub-type names such as `gpio`, `spi`, and `i2c`.
- Support short `-a/--amend` paths under the selected board directory, for example `-a sub_board_800_480_lcd`.
- Add support for I80 LCD (`display_lcd` with `sub_type: i80`)
- Add support for custom button (`button` with `sub_type: custom`)
- Added full board support for **ESP32-S3 BOX2**, including GPIO expander, ES8389 audio codec, SPI SD card, I80 ST7789 LCD, and custom buttons.
- Added full board support for **ESP32-P4-EYE**, including PDM microphone, SDMMC SD card, SPI LCD, CSI camera, GPIO buttons, flashlight LED, and power controls.
- Added the `display_lvgl` example for initializing a Board Manager LCD device and running an LVGL test UI.
- Updated **M5Stack Tab5** support to handle both ILI9881C/GT911 and ST7123 panel/touch variants through runtime probing and board-specific setup.

### Bug Fixes

- Reject duplicate device and peripheral names when parsing board YAML, preventing ambiguous generated configs.

## 0.5.11

### ⚠️ Important Changes

- Added `-a/--amend` for board generation. The new mode requires a directory containing a `board_amend.yaml` manifest. Every file that should participate — YAML fragments, C sources, headers, `sdkconfig.defaults.board`, `Kconfig.projbuild` — must be listed explicitly in the `apply:` list. There is **no auto-discovery and no directory items**; the manifest is the single source of truth. Later list entries override earlier ones.
- Added support for `gen_skip` keywords, Configuring `gen_skip` for unused devices/peripherals in the amend file will skip the parsing and generation of those devices/peripherals during the board manager's build phase. Users need to be aware of dependencies and potential compilation issues.
- Added sdkconfig default override marking: when a later defaults source sets the same `CONFIG_` symbol, the earlier active line is commented with `BMGR_CONFIG_OVERRIDE`.

### Features

- Appended sdkconfig defaults in deterministic order: generated Board Manager defaults, base-board `sdkconfig.defaults.board`, then every `apply:` entry whose basename is `sdkconfig.defaults.board` (in manifest order).
- Appended `Kconfig.projbuild` in the same order: generated section, base-board `Kconfig.projbuild`, then every `apply:` entry whose basename is `Kconfig.projbuild`.
- Added schema validation helpers for board device/peripheral YAML fields, including warnings for unsupported fields.
- Added support for **esp32_s31_function_coreboard_1** board, supported devices includes:
  Codec and LED Strip

### Docs

- Updated `README.md` / `README_CN.md` and `docs/how_to_customize_board*.md` for the new amend flow.

### Tests

- Added `test_apps/components/test_amend_features/` (plus an out-of-tree `boards/test_amend_features_extra/`) and `test_amend_features_board.py`, covering happy paths and every documented error case.

## 0.5.10

### ⚠️ Breaking Change

- Added generic **lcd_touch** device support with I2C sub_type, and migrated supported boards from legacy LCD touch definitions. Code depending on the legacy `ESP_BOARD_DEV_LCD_TOUCH_I2C_SUPPORT` macro may be incompatible

### Docs

- Updated README quick start to recommend `esp-bmgr-assist` as the preferred setup flow
- Added `dev_lcd_touch_i2c` to `dev_lcd_touch` migration guides and an optional AI Skill for assisted migration
- Removed the prebuild script and related documentation; it is no longer a recommended workflow

### Features

- Added IDF-version based component source selection for peripherals, and updated RMT/MCPWM implementations for IDF v6.x compatibility
- Added I2C effective address tracking and query API for devices that support address probing or override
- Added **led_strip** device support with RMT and SPI sub_type implementations
- Added **rgb** sub_type support for **display_lcd**
- Added support for **esp32_s31_korvo1** board, supported devices includes:
  Codec, RGB LCD, LCD Touch, LED Strip and Power Control

### Bug Fixes

- Fixed resource cleanup and shared bus reference handling for several devices during init/deinit failure paths
- Fixed IDF v6.x I2S compatibility when the active target already defines `SOC_I2S_NUM`
- Fixed audio codec PA default pin handling by using `-1` when no PA control peripheral is configured
- Fixed PDM RX HP-filter config generation to emit HP-filter fields only when the active chip supports `SOC_I2S_SUPPORTS_PDM_RX_HP_FILTER`

## 0.5.9

### ⚠️ Important Change

- Added a unified board metadata generation flow that produces gen_board_metadata.yaml, consolidating board devices, peripherals, dependencies and IO metadata
- Added runtime device config override APIs: `esp_board_device_override_config()` and `esp_board_device_restore_config()`, and updated **init**, **get_config**, and **callback_register** to use the effective runtime config

### Features

- Extended generated device descriptors to include sub_type
- Added or updated sdkconfig.defaults.board for several boards
- Added support for **esp_hi** board, supported devices includes:
  ADC Mic and PDM Speaker, LCD, GPIO Button
- Added global callback default log info

## 0.5.8

### ⚠️ Important Change

- Add preferred IDF action `idf.py bmgr` with the same options as `gen-bmgr-config`; keep `idf.py gen-bmgr-config` as a legacy alias
- When switching boards, back up the removed `sdkconfig` to `components/gen_bmgr_codes/sdkconfig.bmgr_board.old` instead of the project root
- Clarify the intended role of the YAML **`version`** field in Board Manager (schema / parsing contract vs. other meanings such as Component Manager `dependencies`)
- Emit **warnings** at generation time when an unsupported schema **`version`** tag is present (supported forms documented in README and customization guides)
- Keep `gen_codes/Kconfig.in` static for device/peripheral capability symbols only, and generate the selected board symbols in `components/gen_bmgr_codes/Kconfig.projbuild`
- Reduce maximum recursive scan depth from 10 to 3 across all scan paths, including default components directory, override paths defined in main/idf_component.yml, and custom paths specified via -c

### Features

- Reject mixing `bmgr` and `gen-bmgr-config` in a single `idf.py` invocation; reject board name/index as a stray positional argument (use `-b`)
- Support scanning board roots referenced by `main/idf_component.yml` local `override_path` / `path` entries for board-style dependencies

### Bug Fixes

- Use a resolved project path when deleting cached `sdkconfig` JSON after writing board defaults
- Unify project directory resolution for `idf.py -C <project>` and standalone `--project-dir`, so board scanning, relative `--customer-path`, and `bmgr -n` all resolve against the selected project directory
- Include `dev_fs_fat.h` and `dev_power_ctrl.h` in `esp_board_manager_includes.h` when the matching Kconfig options are enabled
- Add `#include "driver/i2s_common.h"` in `dev_audio_codec` for build issues
- Improve script error handling by exiting immediately when YAML parsing fails

### Docs

- Add **board_config_template** document, reduce the difficulty of adapting development boards, quickly obtain the required configuration

## 0.5.7

### ⚠️ Breaking Change

- Replace the board macro definitions from `CONFIG_BOARD_XXX` to `CONFIG_ESP_BOARD_XXX`

### Bug Fixes

- Fixed an issue where board manager configurations were not correctly reflected in `sdkconfig` in certain use cases, and enhanced the validation mechanism

### Important Changes

- Add sdkconfig consistency check on `-b` command, auto-fix mismatched symbols by default, remain skip flag `--skip-sdkconfig-check`
- Add sdkconfig consistency check on global callback, raise warning messages while mismatches occurred, use environment variable `ESP_BOARD_MANAGER_SKIP_SDKCONFIG_CHECK` to skip
- Additionally generate devices and peripherals symbols to `board_manager.defaults`
- Avoid `Kconfig.in` modifications, put the macro definitions of custom boards into `gen_bmgr_codes/Kconfig.projbuild` files

### Features

- Split the `adc_single` and `adc_multi` of the button in the file, keeping it consistent with other devices
- Support ADC Mic and PA-only speaker in `dev_audio_codec`
- Added support for `parlio` sub_type in `dev_display_lcd`
- Added support for `spi` sub_type in `dev_camera`

## 0.5.6

### Modifications

- Upgrade dependency `esp_video` to v2.0.0

## 0.5.5

### Modifications

- Rename `echoear_core_board_v1_0/v1_2` to `esp_vocat_board_v1_0/v1_2`

## 0.5.4

### Bug Fixes

- Fixed a compilation issue caused by default `Kconfig.in`: when re-pulling the component and compiling, the default `Kconfig.in` may cause sdkconfig to be regenerated
- Simplified the script's `root_dir` selection logic, using the script path directly as `root_dir` to avoid potential issues that may arise from specifying multiple IDF_EXTRA_ACTIONS_PATHs

### Features

- Optimize sdkconfig handling: preserve sdkconfig if the target board matches the current board to avoid unnecessary re-configuration
- Clarify that the naming of the development board is based on the folder name, and add name detection to ensure that the name in `board_info.yaml` is consistent with the folder name after the board is determined
- Update csi camera compatibility, support configuring xclk, add ldo periph dependency, automatically initialize ldo when initializing the camera
- Optimize the custom device parsing script to support parsing nested configurations
- Add `board_name` validation, only allow letters (a-z, A-Z), numbers (0-9), and underscores (_). If the name does not comply, this board will be unavailable.

### Modifications

- Reduce unnecessary configurations and files: delete the Kconfig file under the board path, and delete the board and chip fields in `board_devices.yaml` and `board_peripherals.yaml`
- Optimized the scanning logic of the development board, and instead of using the Kconfig file to determine whether it is the development board path, it scans three files: `board_devices.yaml`, `board_info.yaml`, and `board_peripherals.yaml`

## 0.5.3

### Features

- Added [`play_embed_music`](examples/play_embed_music/README.md) example to show how to use board manager to initialize codec and play flash wav audio file
- Added support for M5STACK TAB5, supported devices includes:
  Codec, LCD, LCD Touch, Camera and SD card
- Added support for ESP_BOX_LITE, supported devices includes:
  Codec and LCD
- Adapt to the new version of `esp_io_expander` component by adding support for configuring IO output modes and enabling pull-up/pull-down resistors

### Bug Fixes

- Modified the effective scope of the `board_manager_global_callback` function to ensure that build-related operations can correctly include `board_manager.defaults`
- Fixed an issue where the `pa_pin` configuration of ES8156 did not take effect correctly
- Fixed ledc timer parsing script error for `timer_sel`

### Modifications

- Change the output path of `board_manager.defaults` to `components/gen_bmgr_config/` to exclude it from git diffs

## 0.5.2

### Bug Fixes

- Fixed an issue where the dev_display_lcd mirror_x/y and swap_xy configurations were not taking effect correctly
- Fixed compilation issue when the `sdkconfig.defaults` file not exists

## 0.5.1

### ⚠️ Important Changes

- Changed board defaults to use `board_manager.defaults` file instead of appending to `sdkconfig.defaults`. Board-specific configurations are now automatically applied via `SDKCONFIG_DEFAULTS` environment variable during build/menuconfig/reconfigure.
- Changed backup file from `sdkconfig.bmgr_board.backup` to `sdkconfig.bmgr_board.old`
- Use `dev_display_lcd` to replace `dev_display_lcd_spi` in esp_vocat_board_v1_1/v1_2, esp32_s3_korvo2_v3, esp_box_3, m5stack_cores3, dual_eyes_board_v1_0
- Use `dev_fs_fat` to replace `dev_fatfs_sdcard` and `dev_fatfs_sdcard_spi` in esp_vocat_board_v1_1/v1_2, esp32_s3_korvo2_v3, esp_box_3, m5stack_cores3, esp32_p4_function_ev, lyrat_mini_v1_1
- Add `dev_power_ctrl` device support for esp_vocat_board_v1_1/v1_2, replace `dev_gpio_ctrl` used to apply power
- Removed support for `dev_display_lcd`, `dev_fatfs_sdcard`, `dev_fatfs_sdcard_spi` and related test code

### New Script

- Add a new script `create_board.py` to simplify the process of creating a new board.
  This script simplifies the process of copying configurations from different peripheral and device directories when users add new boards, provides an interactive new board creation process, allowing sequential selection of chip, device, and peripherals. After passing the peripheral dependency check, the script automatically creates four configuration files required for the board.
  - Usage:

    ```python
    # Create a new board in default path: components/<board_name>
    idf.py gen-bmgr-config -n <board_name>

    # Create a new board in specific path:
    idf.py gen-bmgr-config -n path/to/board/<board_name>
    ```

  - Note: It is recommended not to run create_board.py directly as there may be path issues.

### Features

- Added prebuild script for convenient compilation
- Added global callback to auto-inject board defaults via SDKCONFIG_DEFAULTS mechanism
- Supported `-D SDKCONFIG_DEFAULTS=xxx` parameter with automatic merging

### Modifications

- Added support for IDF v6.x (trial version)
  - Added adapter for periph_i2s
  - Added warning for periph_rmt, periph_pcnt, periph_mcpwm, dev_display_lcd_sub_dsi (not supported by IDF v6.x yet)
- Refine sub device support for dev_button, splitting the sub_type `adc` into `adc_single` and `adc_multi`, splitting the `multi_click` configuration into `multi_click` and `click_counts`. Keep the enabling of `multi_click` and the specific number of clicks as two separate configuration items, consistent with the configuration approach used for `long_press_start` and `long_press_up`
- Modify CMakeLists.txt to fix the driver/xxx.h header file undecleared issue in IDF v6.x
- Renamed `apply_board_sdkconfig_defaults` to `generate_board_manager_defaults` for clarity
- Removed legacy methods for sdkconfig.defaults manipulation

### Bug Fixes

- Fixed an issue that find_project_root finding unrelated projects
- Fixed an issue where `CMakeLists.txt` generated on the Windows platform would cause compilation errors due to the `\` in paths

## 0.5.0

### ⚠️ Important Changes

- Board Switching Now Deletes `sdkconfig`: When switching boards, the script automatically backs up `sdkconfig` to `sdkconfig.bmgr_board.backup` and removes the original to prevent configuration pollution. Additionally, board-specific configurations from `boards/<board_name>/sdkconfig.defaults.board` are automatically appended to your project's `sdkconfig.defaults`.
- Simplified board selection - board name/index as direct parameter (gen_bmgr_config_codes.py only)
- Removed automatic sdkconfig modification (breaking change)

### Features

- Added `-x, --clean` command to clean generated files and reset CMakeLists.txt and idf_component.yml
- Enhanced board selection - board name/index as direct parameter (gen_bmgr_config_codes.py only)
- Added comprehensive test suite with Python pytest
- Added 7 test boards for testing coverage
- Enhanced board scanning mechanism for better discovery
- Enhanced board parameter handling in test cases
- Added support for `sdkconfig.defaults.board` file in each board directory. When switching boards, the script automatically appends board-specific configurations to the project's `sdkconfig.defaults` file.
- Added automatic `sdkconfig` backup to `sdkconfig.bmgr_board.backup` when switching boards
- Implement sub_type field for device configurations, add hierarchical Kconfig generation (ESP_BOARD_DEV_SUB<SUB_TYPE>_SUPPORT)
- Add unified entry registration system using linker sections
- Implement device extra function registration interface `EXTRA_FUNC_IMPLEMENT`
- Devices type support:
  - Create FS_FAT device with SDMMC/SPI sub-type implementations, `dev_fs_sdcard` and `dev_fs_sdcard_spi` while be deprecated in feature version
  - Create DISPLAY_LCD device with SPI/DSI sub-type implementations, `dev_display_lcd_spi` while be deprecated in feature version
  - Create BUTTON device with GPIO/ADC sub-type implementations
  - Create CAMERA device with DVP/CSI sub-type implementations
  - Create POWER_CTRL device, added `power_ctrl_device` attribute in `esp_board_device_desc_t`, for devices configured with this attribute, the power will be automatically turned on during initialization
- Board support:
  - Added lcd, camera support for `esp32_p4_function_ev` board
- Peripheral type support:
  - UART, ADC, RMT, PCNT, DAC, SDM, MCPWM, ANACMPR, LDO and DSI.
- Added [`play_sdcard_music`](example/play_sdcard_music/README.md) example to show how to use board manager to initialize codec and play wav audio files
- Added [`record_to_sdcard`](example/record_to_sdcard/README.md) example to show how to use board manager to initialize codec and record wav audio files

### Modifications

- Added `clk_src` configuration for `dev_audio_codec`
- Reorganized the peripherals directory structure
- Modify the periph role macro definition from string to enum
- Removed the unused periph type macro definition and added the commonly used periph name macro definition

### Bug Fixes

- Fixed pa active_level configuration for `esp32_p4_function_ev` board

## 0.4.8

### Bug Fixes

- Fixed the issue where the configuration of the periph_ledc was not correctly obtained during the initialization of dev_ledc_ctrl
- Added `need_reset` configuration to control whether to reset lcd during the initialization of `display_lcd_spi`
- Modified the default configuration of esp_vocat_board_v1_2 to prevent screen flickering during initialization
- Fixed incorrect PA gain assigned for codec_device

### Features

- Added gpio_led support for esp_vocat_board_v1_2

## 0.4.7

### Features

- Added board support for M5STACK CORES3
  - Complete YAML configuration files (board_info.yaml, board_peripherals.yaml, board_devices.yaml)
  - Support for AW88298 DAC, ES7210 ADC, ILI9342 LCD, FT5X06 LCD TOUCH, AW9523B GPIO EXPANDER, AXP2101 PMU and SD card devices
  - I2C, I2S, SPI and GPIO peripherals configuration
- Supported configuring invert_color during lcd_spi initialization

### Bug Fixes

- Fixed the issue where the codec's gain configuration was not taking effect correctly
- Fixed the issue with incorrect usage of handle for sdcard and sdcard_spi
- Modified the GPIO expander and customer device test cases to make them more generic
- Fixed the test app to allow sdcard_spi to also function properly in codec testing

## 0.4.6

### Bug Fixes

- Fixed the SD card mount failure issue

## 0.4.5

### Bug Fixes

- Fix `periph_i2s_deinit` channel delete
- Fix i2s config `total_slot` for esp32_s3_korvo2_v3

## 0.4.4

### Bug Fixes

- Delete build/config/sdkconfig.json after updating sdkconfig to ensure component manager uses the latest configuration

## v0.4.3

### Bug Fixes

- Reduce the default spi max_transfer_sz value for esp_vocat_board_v1_2 to avoid allocating excessive memory

## v0.4.2

### Features

- Added full board support for ESP32 Lyrat Mini V1.1
  - Complete YAML configuration files (board_info.yaml, board_peripherals.yaml, board_devices.yaml)
  - Support for ES8311 DAC, ES7243E ADC, and SD card devices
  - I2C, I2S, and GPIO peripherals configuration
- Enhanced I2S peripheral support with improved configuration handling
- Added `board_utils.py` helper functions for board configuration

### Bug Fixes

- Fixed build errors caused by incorrect use of `extern "C"` guards in `esp_board_manager_includes.h`
- Removed unused dependency on `test_apps`
- Updated audio codec device implementation for better compatibility
- Appended `esp_board_manager_defs.h` to `esp_board_manager_includes.h` to ensure all necessary header files are included

## v0.4.1

### Features

- Renamed esp_board_manager_ext.py to idf_ext.py for compatibility with ESP-IDF v6.0 auto-discovery
- Update `Kconfig.in` with new configuration options to hide the board selection menu
- Update the README to include information about how to add new boards and the development roadmap
- Added the esp_board_periph_ref_handle and esp_board_periph_unref_handle APIs to obtain and release a handle
- Added esp_board_find_utils.h and esp_board_manager_includes.h
- Added `esp_board_device_get_config_by_handle()` API for finding device configuration by handle

### Bug Fixes

- Delete only `build/CMakeCache.txt` to avoid a full clean when switching boards
- Fixed the configuration of the sdmmc sdcard host slot, ensuring the configuration for the host slot in the yml file takes effect correctly
- Using slot 0 to drive the sdcard for p4_function board, avoiding conflict with wifi hosted
- Correct the error codes

## v0.4.0

### Features

- Add `init_skip` field to control device auto-initialization
- Add custom device type with test support
- Add gpio expander device type with test support
- Add camera device type with test support, support dvp bus type now
- Instead of modifying idf_component.yml, the board manager uses a Kconfig option to handle dynamic dependencies
- Add `adc_channel_labels` field to audio codec for better channel identification
- Add board selection priority documentation and sdkconfig troubleshooting guide
- Instead of copying board source files to gen_bmgr_codes, now reference them directly via SRC_DIRS and INCLUDE_DIRS to avoid duplication.
- Add device dependencies support with `${BOARD_PATH}` variable resolution
- Add sdspi sdcard device type
- Add `esp_board_device_find_by_handle()` API for finding device by handle
- Add board information output to CMakeLists.txt generation
- Update esp_codec_dev dependency to version `~1.5`
- Refine dependency for esp_codec_dev
- Update README with dependencies usage guide
- Update `CONFIG_IDF_TARGET` in sdkconfig according to the chip name specified in `board_info.yaml`
- Clear the build directory to get the correct dependencies when switching boards

### Supported Boards

- **ESP32-S3 Korvo2 V3**: Full LCD, LCD Touch, DVP Camera support
- **ESP32-P4 Function-EV**: Codec, SD card supported

## v0.3.0 (Initial Release)

### Core Features

- **ESP Board Manager**: Initial release of comprehensive board configuration management system
- **YAML-based Configuration**: Support for `board_peripherals.yaml` and `board_devices.yaml` configuration files
- **Automatic Code Generation**: Modular code generation system with 8-step streamlined process
- **Multi-path Board Scanning**: Support for Default, Customer, and Components board paths
- **Automatic Dependency Management**: Smart component dependency detection and `idf_component.yml` updates
- **SDK Configuration Automation**: Automatic ESP-IDF feature enabling based on board requirements

### Supported Boards

- **ESP-Vocat Board V1.0**: Full audio, LCD, touch, and SD card support
- **ESP-BOX-3**: ESP32-S3 development board with I2C, I2S, SPI, LEDC, and GPIO support
- **Dual Eyes Board V1.0**: Dual LCD display with touch support
- **ESP32-S3 Korvo2 V3**: Full audio and SD card support
- **ESP32-S3 Korvo2L**: Full audio and SD card support
- **ESP32 Lyrat Mini V1.1**: YAML configurations support
- **ESP32-C5 Spot**: YAML configurations support

### Peripheral Support

- **I2C**: Full support with type safety
- **I2S**: Complete audio interface support
- **SPI**: Full peripheral and device support
- **LEDC**: PWM and LED control support
- **GPIO**: GPIO support

### Device Support

- **Audio Codecs**: ES8311, ES7210, and other audio codec devices
- **SD Cards**: FATFS filesystem support
- **LCD Displays**: SPI LCD with LVGL integration
- **Touch Input**: I2C touch controller support
- **SPIFFS Filesystem**: Embedded filesystem support
- **LEDC Control**: LED brightness and PWM control
- **GPIO Control**: GPIO output control

### APP Interfaces

- **Board Manager API**: `esp_board_manager_init()`, `esp_board_manager_deinit()`, `esp_board_manager_print()`
- **Peripheral API**: `esp_board_manager_get_periph_config()`, `esp_board_manager_get_periph_handle()`
- **Device API**: `esp_board_manager_get_device_config()`, `esp_board_manager_get_device_handle()`
- **Error Handling**: Comprehensive error codes and macros (`ESP_BOARD_RETURN_ON_ERROR`)

### Documentation & Testing

- **Comprehensive Documentation**: README, API documentation, and configuration guides
- **Test Applications**: Complete test suite for all peripherals and devices
- **Configuration Rules**: Detailed YAML configuration rules and best practices
