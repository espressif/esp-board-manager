显示屏 display_lcd
==================

:link_to_translation:`en:[English]`

.. _display-lcd-intro:

简介
------

``display_lcd`` 设备用于描述 LCD 显示屏，并在初始化阶段创建 ``esp_lcd_panel_handle_t`` 与可选的 panel IO 句柄。应用通过 :cpp:func:`esp_board_manager_get_device_handle` 获取 ``dev_display_lcd_handles_t``，再使用 ESP-IDF ``esp_lcd_panel_ops`` 或上层图形库访问屏幕。

该类型按 ``sub_type`` 选择显示接口。当前设备模板覆盖 ``dsi``、``spi``、``i80``、``rgb``、``rgb_3wire_spi`` 与 ``parlio``。除纯 ``rgb`` 外，每种路径都必须在板级 ``setup_device.c`` 中提供匹配的 LCD 工厂函数。

.. _display-lcd-usage-modes:

支持的使用模式
---------------------

``display_lcd`` 以 ``sub_type`` 作为分类轴：

- :ref:`display-lcd-dsi`
- :ref:`display-lcd-spi`
- :ref:`display-lcd-i80`
- :ref:`display-lcd-rgb`
- :ref:`display-lcd-rgb-3wire-spi`
- :ref:`display-lcd-parlio`

.. _display-lcd-min-config:

最小配置
------------

.. _display-lcd-dsi:

DSI（``sub_type: dsi``）
^^^^^^^^^^^^^^^^^^^^^^^^^^

完整字段见 :ref:`display-lcd-dsi-full`。

``dsi`` 模式用于 MIPI DSI 屏。当前写法通过 ``dsi_name`` 绑定 ``dsi`` 外设，并通过 ``ldo_name`` 绑定 ``ldo`` 外设。为兼容旧配置，省略这些绑定时解析器可回退到外设表中的第一个全局 ``dsi``/``ldo`` 外设，并输出迁移告警；新配置应使用显式绑定。

``board_peripherals.yaml``：

.. code-block:: yaml

    peripherals:
      - name: ldo_mipi
        type: ldo
        config:
          chan_id: 3                      # [TO_BE_CONFIRMED] LDO channel ID
          voltage_mv: 2500                # [TO_BE_CONFIRMED] Output voltage in millivolts
          adjustable: 1
          owned_by_hw: 0

      - name: dsi_display
        type: dsi
        config:
          bus_id: 0
          data_lanes: 2
          phy_clk_src: 0
          lane_bit_rate_mbps: 1000        # [TO_BE_CONFIRMED] Bit rate per data lane in Mbps

``board_devices.yaml``：

.. code-block:: yaml

    devices:
      - name: display_lcd
        type: display_lcd
        sub_type: dsi
        chip: ek79007                     # [TO_BE_CONFIRMED] LCD chip type
        dependencies:
          espressif/esp_lcd_ek79007: "^1.0.0"
        config:
          reset_gpio_num: 27              # [IO] GPIO pin for reset signal
          bits_per_pixel: 24              # [TO_BE_CONFIRMED]
          dpi_config:
            dpi_clock_freq_mhz: 48        # [TO_BE_CONFIRMED]
            pixel_format: LCD_COLOR_PIXEL_FORMAT_RGB888
            in_color_format: LCD_COLOR_FMT_RGB888
            out_color_format: LCD_COLOR_FMT_RGB888
            video_timing:
              h_size: 1024                # [TO_BE_CONFIRMED]
              v_size: 600                 # [TO_BE_CONFIRMED]
              hsync_back_porch: 120       # [TO_BE_CONFIRMED]
              hsync_pulse_width: 10       # [TO_BE_CONFIRMED]
              hsync_front_porch: 120      # [TO_BE_CONFIRMED]
              vsync_back_porch: 20        # [TO_BE_CONFIRMED]
              vsync_pulse_width: 1        # [TO_BE_CONFIRMED]
              vsync_front_porch: 10       # [TO_BE_CONFIRMED]
        peripherals:
          - ldo_name: ldo_mipi
          - dsi_name: dsi_display

.. _display-lcd-spi:

SPI（``sub_type: spi``）
^^^^^^^^^^^^^^^^^^^^^^^^^^

完整字段见 :ref:`display-lcd-spi-full`。

``spi`` 模式用于通过 SPI panel IO 发送命令与像素数据的屏，设备依赖 ``spi`` 外设。

``board_peripherals.yaml``：

.. code-block:: yaml

    peripherals:
      - name: spi_master
        type: spi
        config:
          spi_bus_config:
            spi_port: SPI3_HOST           # [TO_BE_CONFIRMED] SPI port
            mosi_io_num: 37               # [IO] MOSI pin
            miso_io_num: 35               # [IO] MISO pin
            sclk_io_num: 36               # [IO] SCLK pin
            quadwp_io_num: -1             # [IO]
            quadhd_io_num: -1             # [IO]
            max_transfer_sz: 32000

``board_devices.yaml``：

.. code-block:: yaml

    devices:
      - name: display_lcd
        type: display_lcd
        sub_type: spi
        chip: ili9341                     # [TO_BE_CONFIRMED] LCD chip type
        dependencies:
          espressif/esp_lcd_ili9341: "*"
        config:
          x_max: 320                      # [TO_BE_CONFIRMED]
          y_max: 240                      # [TO_BE_CONFIRMED]
          io_spi_config:
            cs_gpio_num: 3                # [IO]
            dc_gpio_num: 35               # [IO]
            pclk_hz: 40000000             # [TO_BE_CONFIRMED]
          lcd_panel_config:
            reset_gpio_num: -1            # [IO]
            bits_per_pixel: 16            # [TO_BE_CONFIRMED]
        peripherals:
          - spi_name: spi_master

.. _display-lcd-i80:

I80（``sub_type: i80``）
^^^^^^^^^^^^^^^^^^^^^^^^^^

完整字段见 :ref:`display-lcd-i80-full`。

``i80`` 模式使用 ``esp_lcd_new_i80_bus`` 与 ``esp_lcd_new_panel_io_i80`` 创建 panel IO，不依赖 ``spi`` 外设；I80 总线由设备内部基于 ``bus_config`` 创建，无需新增 ``board_peripherals.yaml`` 条目。

``board_devices.yaml``：

.. code-block:: yaml

    devices:
      - name: display_lcd
        type: display_lcd
        sub_type: i80
        chip: ili9341                     # [TO_BE_CONFIRMED] LCD chip type
        dependencies:
          espressif/esp_lcd_ili9341: "*"
        config:
          x_max: 240                      # [TO_BE_CONFIRMED]
          y_max: 280                      # [TO_BE_CONFIRMED]
          bus_config:
            dc_gpio_num: 7                # [IO]
            wr_gpio_num: 8                # [IO]
            data_gpio_nums: [9, 10, 11, 12, 13, 14, 15, 16]  # [IO]
            bus_width: 8                  # [TO_BE_CONFIRMED] 8 or 16
            max_transfer_bytes: 4092
          io_config:
            cs_gpio_num: 6                # [IO]
            pclk_hz: 10000000             # [TO_BE_CONFIRMED]
          panel_config:
            reset_gpio_num: -1            # [IO]
            bits_per_pixel: 16            # [TO_BE_CONFIRMED]

.. _display-lcd-rgb:

RGB（``sub_type: rgb``）
^^^^^^^^^^^^^^^^^^^^^^^^^^

完整字段见 :ref:`display-lcd-rgb-full`。

``rgb`` 模式使用 RGB LCD 外设直接输出像素数据，不调用通用 ``lcd_panel_factory_entry_t``；RGB 总线 GPIO 在设备 ``rgb_panel_config`` 中配置，无需新增 ``board_peripherals.yaml`` 条目。

``board_devices.yaml``：

.. code-block:: yaml

    devices:
      - name: display_lcd
        type: display_lcd
        sub_type: rgb
        chip: generic_rgb
        config:
          bits_per_pixel: 16
          rgb_panel_config:
            data_width: 16                # [TO_BE_CONFIRMED]
            hsync_gpio_num: 44            # [IO]
            vsync_gpio_num: 45            # [IO]
            de_gpio_num: 43               # [IO]
            pclk_gpio_num: 40             # [IO]
            data_gpio_nums: [8, 9, 10, 11, 12, 13, 14, 15, 16, 17, 18, 19, 33, 34, 35, 36]  # [IO]
            timings:
              pclk_hz: 18000000           # [TO_BE_CONFIRMED]
              h_res: 800                  # [TO_BE_CONFIRMED]
              v_res: 480                  # [TO_BE_CONFIRMED]

.. _display-lcd-rgb-3wire-spi:

RGB + 3-wire SPI（``sub_type: rgb_3wire_spi``）
^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^

完整字段见 :ref:`display-lcd-rgb-3wire-spi-full`。

``rgb_3wire_spi`` 模式在 RGB 像素总线之外增加 3-wire SPI 初始化 IO，无需 ``spi`` 外设；3-wire SPI 初始化线可直接使用 SoC GPIO，或通过 ``gpio_expander`` 设备提供。

``board_devices.yaml``：

.. code-block:: yaml

    devices:
      - name: display_lcd
        type: display_lcd
        sub_type: rgb_3wire_spi
        chip: generic_rgb_3wire_spi       # [TO_BE_CONFIRMED] LCD chip type
        dependencies:
          espressif/esp_lcd_panel_io_additions: "*"
          espressif/esp_lcd_generic: "*"  # [TO_BE_CONFIRMED]
        config:
          io_3wire_spi_config:
            io_expander_name: ""
            line_config:
              cs_io_type: IO_TYPE_GPIO
              cs_gpio_num: -1             # [IO]
              scl_io_type: IO_TYPE_GPIO
              scl_gpio_num: -1            # [IO]
              sda_io_type: IO_TYPE_GPIO
              sda_gpio_num: -1            # [IO]
          rgb_panel_config:
            hsync_gpio_num: -1            # [IO]
            vsync_gpio_num: -1            # [IO]
            de_gpio_num: -1               # [IO]
            pclk_gpio_num: -1             # [IO]
            data_gpio_nums: [-1, -1, -1, -1, -1, -1, -1, -1, -1, -1, -1, -1, -1, -1, -1, -1]  # [IO]
            timings:
              pclk_hz: 16000000           # [TO_BE_CONFIRMED]
              h_res: 480                  # [TO_BE_CONFIRMED]
              v_res: 480                  # [TO_BE_CONFIRMED]
          lcd_panel_config:
            reset_gpio_num: -1            # [IO]
            bits_per_pixel: 18            # [TO_BE_CONFIRMED]

.. _display-lcd-rgb-user-fbs:

RGB 自定义用户帧缓冲区
^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^

完整字段见 :ref:`display-lcd-rgb-full`。

``rgb`` 与 ``rgb_3wire_spi`` 类型的 LCD 在 ESP-IDF v6.0 及以上版本支持 ``user_fbs_func`` 字段。该字段不是函数指针，而是通过 ``DEVICE_EXTRA_FUNC_REGISTER`` 注册的板级回调名称，用于向 RGB LCD 驱动提供应用或板级代码管理的帧缓冲区。

在 ``board_devices.yaml`` 中，将 ``user_fbs_func`` 写在 ``rgb_panel_config`` 下：

.. code-block:: yaml

    devices:
      - name: display_lcd
        type: display_lcd
        sub_type: rgb
        config:
          rgb_panel_config:
            num_fbs: 2
            user_fbs_func: lcd_rgb_user_fbs

板级代码需要注册同名回调：

.. code-block:: c

   #include "dev_display_lcd.h"
   #include "esp_board_extra_func_entry.h"

   static int lcd_rgb_user_fbs(const dev_display_lcd_config_t *lcd_cfg,
                               dev_display_lcd_rgb_user_fbs_action_t action,
                               void *user_fbs[ESP_RGB_LCD_PANEL_MAX_FB_NUM])
   {
       switch (action) {
       case DEV_DISPLAY_LCD_RGB_USER_FBS_GET:
           /* Allocate or assign board-provided frame buffers, then fill user_fbs[]. */
           return 0;
       case DEV_DISPLAY_LCD_RGB_USER_FBS_RELEASE:
           /* Release resources acquired during GET if needed. */
           return 0;
       default:
           return -1;
       }
   }

   DEVICE_EXTRA_FUNC_REGISTER(lcd_rgb_user_fbs, lcd_rgb_user_fbs);

BMGR 在创建 RGB panel 前调用该回调，并将返回的指针传入 ``esp_lcd_rgb_panel_config_t.user_fbs`` 字段。初始化失败或设备反初始化时，BMGR 再次调用该回调。``GET`` 分支需填入与 ``num_fbs`` 匹配的有效帧缓冲区指针；回调返回非 0 时当作内存申请失败。

使用该字段时，帧缓冲区数量、大小、对齐方式和内存能力需与分辨率、颜色格式、ESP-IDF RGB LCD 驱动要求以及 ``num_fbs`` 配置一致。未使用用户帧缓冲区时，将 ``user_fbs_func`` 留空，由驱动按 ``num_fbs`` 和 ``fb_in_psram`` 等配置管理帧缓冲区。

.. _display-lcd-parlio:

PARLIO（``sub_type: parlio``）
^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^

完整字段见 :ref:`display-lcd-parlio-full`。

``parlio`` 模式使用 ``esp_lcd_new_panel_io_parl`` 创建 panel IO，无需 ``spi`` 外设；PARLIO 数据线、时钟线与控制线均在设备 ``io_parl_config`` 中配置，无需新增 ``board_peripherals.yaml`` 条目。

``board_devices.yaml``：

.. code-block:: yaml

    devices:
      - name: display_lcd
        type: display_lcd
        sub_type: parlio
        chip: ili9341                     # [TO_BE_CONFIRMED]
        dependencies:
          espressif/esp_lcd_ili9341: "*"
        config:
          x_max: 284                      # [TO_BE_CONFIRMED]
          y_max: 240                      # [TO_BE_CONFIRMED]
          io_parl_config:
            dc_gpio_num: 4                # [IO]
            clk_gpio_num: 5               # [IO]
            cs_gpio_num: 6                # [IO]
            data_gpio_nums: [7, -1, -1, -1, -1, -1, -1, -1]  # [IO]
            data_width: 1                 # [TO_BE_CONFIRMED]
            pclk_hz: 40000000             # [TO_BE_CONFIRMED]
            max_transfer_bytes: 11360     # [TO_BE_CONFIRMED]
          lcd_panel_config:
            reset_gpio_num: -1            # [IO]
            bits_per_pixel: 16            # [TO_BE_CONFIRMED]

.. _display-lcd-full-fields:

完整字段
------------

显示方向与画面偏移
^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^

部分面板的可见区域只占控制器显存的一部分。此时，在 ``display_lcd`` 的 ``config`` 中指定可见区域左上角的像素偏移。下例中，交换坐标轴后，可见区域的起点为第 40 列、第 52 行（从 0 开始计数）。

.. code-block:: yaml

    config:
      swap_xy: true
      mirror_x: false
      mirror_y: true
      x_gap: 40
      y_gap: 52

所有 LCD 子类型均支持这些配置字段。BMGR 先请求面板驱动执行镜像和坐标轴交换，再按配置直接调用 ``esp_lcd_panel_set_gap()``\ 。请按最终显示方向填写 ``x_gap`` 和 ``y_gap``\ ，BMGR 不会再次交换这两个值。偏移不改变分辨率，应用绘制时无需再加偏移。

三个方向选项默认为 ``false``\ 。两个偏移量均为 0 至 65535 的整数，单位为像素，默认值为 0。两者均为 0 时，BMGR 跳过偏移设置，保留面板工厂函数已有的配置。若驱动不支持请求的操作或操作失败，BMGR 会记录警告并继续初始化。

DSI 面板同样使用这些方向选项。具体支持的操作取决于面板驱动。液晶屏和触摸设备的方向需分别配置。

.. _display-lcd-area-config:

刷新区域与 TE
^^^^^^^^^^^^^^^^^^

所有 LCD 子类型均可在 ``board_devices.yaml`` 的 ``config`` 中使用以下可选字段。示例中的值为默认值。

.. code-block:: yaml

    config:
      area_align_x: 1  # X 轴起点和宽度的对齐粒度，单位为像素
      area_align_y: 1  # Y 轴起点和高度的对齐粒度，单位为像素
      te_gpio_num: -1  # [IO] 连接面板防撕裂（TE）输出信号的 GPIO

对齐粒度必须为正整数，并能整除对应轴的面板分辨率。粒度为 ``1`` 时，该轴允许任意整数像素的起点和尺寸。

将 ``te_gpio_num`` 设为 ``-1`` 表示未声明接线，其余值须为目标 SoC 支持的输入 GPIO 编号。GPIO 0 可在支持其作为输入的目标上使用。

通过 :cpp:func:`esp_board_manager_get_device_config` 可从 ``dev_display_lcd_config_t`` 读取这些同名字段。绘制局部更新区域前，先按配置对齐区域。若要用 TE 信号同步传输，应用还需确保面板已启用 TE 输出，配置 GPIO 输入，并根据该信号安排传输。

旧板卡配置可省略这些字段，生成时使用默认值。旧版生成器会忽略这些字段。升级 BMGR 后，运行 ``idf.py bmgr -b <board>`` 重新生成板级配置，再重新编译。

.. _display-lcd-dsi-full:

DSI 完整字段
^^^^^^^^^^^^^^^^

.. code-block:: yaml

    # Example board_devices.yaml configuration for LCD Display device
    # This shows how to integrate the LCD display device with DSI and SPI sub device into a board configuration

    # Example LCD Display device with DSI sub device configuration
    - name: display_lcd          # The name of the device, must be unique
      type: display_lcd          # The type of the device, must be unique
      version: 1.0.0
      sub_type: dsi              # The sub type: dsi, spi, or parlio
      chip: generic_lcd          # [TO_BE_CONFIRMED] LCD chip type (generic)
      dependencies:
        espressif/esp_lcd_generic: "*"  # [TO_BE_CONFIRMED] Component dependency for the LCD chip
      config:
        swap_xy: false
        mirror_x: false
        mirror_y: false
        x_gap: 0
        y_gap: 0
        invert_color: false  # Invert color flag (default: false)
        need_reset: true                          # Whether to reset the LCD panel during initialization (default: true)
        reset_gpio_num: 27                        # [IO] GPIO pin for reset signal (use -1 if RST not from SoC)
        rgb_ele_order: LCD_RGB_ELEMENT_ORDER_RGB  # [TO_BE_CONFIRMED] RGB element order (default: RGB)
        # Valid values:
        # - LCD_RGB_ELEMENT_ORDER_RGB
        # - LCD_RGB_ELEMENT_ORDER_BGR
        data_endian: LCD_RGB_DATA_ENDIAN_BIG      # 不用于推导 DSI frame_format，使用 dpi_config.in_color_format
        # Valid values:
        # - LCD_RGB_DATA_ENDIAN_BIG
        # - LCD_RGB_DATA_ENDIAN_LITTLE
        bits_per_pixel: 16                        # [TO_BE_CONFIRMED] Bits per pixel (default: derived from dpi_config color format, 16 for RGB565)
        reset_active_high: 0                      # Reset pin active level (0 = active low)

        # DBI interface configuration (command/parameter transfer)
        dbi_config:
          virtual_channel: 0  # Virtual channel number (default: 0)
          lcd_cmd_bits: 8     # Bit width of LCD command (default: 8)
          lcd_param_bits: 8   # Bit width of LCD parameter (default: 8)

        # DPI interface configuration (pixel data transfer)
        dpi_config:
          virtual_channel: 0                           # Virtual channel number (default: 0)
          dpi_clk_src: MIPI_DSI_DPI_CLK_SRC_DEFAULT    # DPI clock source (default)
          # Valid values (chip-dependent, see soc_periph_mipi_dsi_dpi_clk_src_t):
          # - MIPI_DSI_DPI_CLK_SRC_DEFAULT
          # - MIPI_DSI_DPI_CLK_SRC_XTAL
          # - MIPI_DSI_DPI_CLK_SRC_APLL
          # - MIPI_DSI_DPI_CLK_SRC_PLL_F160M
          # - MIPI_DSI_DPI_CLK_SRC_PLL_F240M
          dpi_clock_freq_mhz: 48                       # [TO_BE_CONFIRMED] DPI pixel clock MHz from panel budget
          pixel_format: LCD_COLOR_PIXEL_FORMAT_RGB565  # [TO_BE_CONFIRMED] Pixel format that used by the MIPI LCD device (default: RGB565)
          # Valid values
          # - LCD_COLOR_PIXEL_FORMAT_RGB565
          # - LCD_COLOR_PIXEL_FORMAT_RGB666
          # - LCD_COLOR_PIXEL_FORMAT_RGB888
          in_color_format: LCD_COLOR_FMT_RGB565        # [TO_BE_CONFIRMED] Input color format (default: RGB565)
          # Valid values
          # - LCD_COLOR_FMT_RGB565
          # - LCD_COLOR_FMT_RGB666
          # - LCD_COLOR_FMT_RGB888
          # - LCD_COLOR_FMT_YUV422
          # - LCD_COLOR_FMT_GRAY8
          out_color_format: LCD_COLOR_FMT_RGB565       # [TO_BE_CONFIRMED] Output color format (default: RGB565)
          num_fbs: 1                                   # Number of frame buffers (default: 1)
          flags:
            use_dma2d: false                         # Use DMA2D for pixel data transfer (default: false)
            disable_lp: false                        # Disable low power mode (default: false)

          # Video timing parameters (resolution + sync signals)
          video_timing:
            h_size: 1024            # [TO_BE_CONFIRMED] Horizontal resolution
            v_size: 600             # [TO_BE_CONFIRMED] Vertical resolution
            hsync_back_porch: 120   # [TO_BE_CONFIRMED] Horizontal back porch
            hsync_pulse_width: 10   # [TO_BE_CONFIRMED] Horizontal sync pulse width
            hsync_front_porch: 120  # [TO_BE_CONFIRMED] Horizontal front porch
            vsync_back_porch: 20    # [TO_BE_CONFIRMED] Vertical back porch
            vsync_pulse_width: 1    # [TO_BE_CONFIRMED] Vertical sync pulse width
            vsync_front_porch: 20   # [TO_BE_CONFIRMED] Vertical front porch

      peripherals:
        - ldo_name: ldo_mipi          # [TO_BE_CONFIRMED] LDO peripheral for dsi power management
        - dsi_name: dsi_display       # [TO_BE_CONFIRMED] DSI peripheral instance used for this display

.. _display-lcd-spi-full:

SPI 完整字段
^^^^^^^^^^^^^^^^

.. code-block:: yaml

    # Example LCD Display device with SPI sub device configuration
    - name: display_lcd          # The name of the device, must be unique
      type: display_lcd          # The type of the device, must be unique
      version: 1.0.0
      sub_type: spi              # The sub type: dsi, spi, or parlio
      chip: generic_lcd          # [TO_BE_CONFIRMED] LCD chip type (e.g., st77916, st7789, ili9341, gc9a01)
      dependencies:
        espressif/esp_lcd_generic: "*"  # [TO_BE_CONFIRMED] Component dependency for the LCD chip
      config:
        swap_xy: false
        mirror_y: false
        mirror_x: false
        x_max: 320                          # [TO_BE_CONFIRMED] Horizontal resolution
        y_max: 240                          # [TO_BE_CONFIRMED] Vertical resolution
        invert_color: false                 # Invert color flag (default: false)
        need_reset: true                    # Whether to reset the LCD panel during initialization (default: true)
        # esp_lcd_panel_io_spi_config_t fields for SPI communication
        io_spi_config:
          cs_gpio_num: -1                   # [IO] GPIO pin for Chip Select (default: -1)
          dc_gpio_num: -1                   # [IO] GPIO pin for Data/Command (default: -1)
          spi_mode: 0                       # Traditional SPI mode (0~3) (default: 0)
          pclk_hz: 40000000                 # [TO_BE_CONFIRMED] Frequency of pixel clock (default: 40MHz)
          trans_queue_depth: 1              # Size of internal transaction queue (default: 1)
          lcd_cmd_bits: 8                   # Bit-width of LCD command (default: 8)
          lcd_param_bits: 8                 # Bit-width of LCD parameter (default: 8)
          cs_ena_pretrans: 0                # CS pre-transmission cycles (default: 0)
          cs_ena_posttrans: 0               # CS post-transmission cycles (default: 0)
          flags:
            dc_high_on_cmd: false           # DC level = 1 indicates command transfer (default: false)
            dc_low_on_data: false           # DC level = 0 indicates color data transfer (default: false)
            dc_low_on_param: false          # DC level = 0 indicates parameter transfer (default: false)
            octal_mode: false               # Octal mode (8 data lines) (default: false)
            quad_mode: false                # Quad mode (4 data lines) (default: false)
            sio_mode: false                 # Single line mode (default: false)
            psram_dma_direct: false         # IDF v6.1+: DMA directly from PSRAM color buffers (default: false)
            lsb_first: false                # false：MSB bit first；true：LSB bit first (default: false)
            cs_high_active: false           # CS line is low active (default: false)

        # esp_lcd_panel_dev_config_t fields for panel configuration
        lcd_panel_config:
          reset_gpio_num: -1                # Reset GPIO pin (default: -1); set to SoC pin [IO] when RST is on GPIO
          rgb_ele_order: LCD_RGB_ELEMENT_ORDER_RGB  # [TO_BE_CONFIRMED] RGB element order (default: RGB)
          # Valid values:
          # - LCD_RGB_ELEMENT_ORDER_RGB
          # - LCD_RGB_ELEMENT_ORDER_BGR
          data_endian: LCD_RGB_DATA_ENDIAN_BIG      # 16 位 SPI frame_format：BIG=RGB565_BE，LITTLE=RGB565_LE
          # Valid values:
          # - LCD_RGB_DATA_ENDIAN_BIG
          # - LCD_RGB_DATA_ENDIAN_LITTLE
          bits_per_pixel: 16                # [TO_BE_CONFIRMED] Bits per pixel (default: 16)
          flags:
            reset_active_high: false        # Reset pin active level (default: false)

          # Chip-specific configuration
          vendor_config: null                 # Vendor-specific configuration (default: NULL)

      peripherals:
        - spi_name: spi_master                  # [TO_BE_CONFIRMED] SPI peripheral for LCD communication

.. _display-lcd-i80-full:

I80 完整字段
^^^^^^^^^^^^^^^^

.. code-block:: yaml

    # Example LCD Display device with I80 sub device configuration
    - name: display_lcd          # The name of the device, must be unique
      type: display_lcd          # The type of the device, must be unique
      version: default
      sub_type: i80              # The sub type of the device, must be 'dsi', 'spi' or 'i80'
      chip: generic_lcd          # [TO_BE_CONFIRMED] LCD chip type (e.g., st7789, nt35510, ili9341)
      dependencies:
        espressif/esp_lcd_generic: "*"  # [TO_BE_CONFIRMED] Component dependency for the LCD chip
      config:
        swap_xy: false
        mirror_y: false
        mirror_x: false
        x_max: 240                          # [TO_BE_CONFIRMED] Horizontal resolution
        y_max: 280                          # [TO_BE_CONFIRMED] Vertical resolution
        invert_color: true                  # Invert color flag (default: true)
        need_reset: true                    # Whether to reset the LCD panel during initialization (default: true)

        # esp_lcd_i80_bus_config_t fields for I80 bus configuration
        bus_config:
          dc_gpio_num: -1                   # [IO] GPIO used for D/C line
          wr_gpio_num: -1                   # [IO] GPIO used for WR line
          clk_src: 0                        # Clock source for the I80 LCD peripheral (default: 0)
          data_gpio_nums: []                # [IO] GPIOs used for data lines (D0-D15)
          bus_width: 8                      # Number of data lines, 8 or 16 (default: 8)
          max_transfer_bytes: 4092          # Maximum transfer size (default: 4092)
          dma_burst_size: 64                # DMA burst size in bytes (default: 64)
          flags:
            allow_pd: false                 # IDF v6+: allow power domain off in sleep (default: false)

        # esp_lcd_panel_io_i80_config_t fields for Panel IO configuration
        io_config:
          cs_gpio_num: -1                   # [IO] GPIO used for CS line (-1 if exclusive)
          pclk_hz: 10000000                 # Frequency of pixel clock (default: 10MHz)
          trans_queue_depth: 10             # Transaction queue size (default: 10)
          lcd_cmd_bits: 8                   # Bit-width of LCD command (default: 8)
          lcd_param_bits: 8                 # Bit-width of LCD parameter (default: 8)
          dc_levels:
            dc_idle_level: 0                # Level of DC line in IDLE phase
            dc_cmd_level: 0                 # Level of DC line in CMD phase
            dc_dummy_level: 0               # Level of DC line in DUMMY phase
            dc_data_level: 1                # Level of DC line in DATA phase
          flags:
            cs_active_high: false           # CS line is high active (default: false)
            reverse_color_bits: false       # Reverse the data bits
            swap_color_bytes: false         # Swap adjacent two color bytes
            pclk_active_neg: false          # Write data on falling edge of WR
            pclk_idle_low: false            # WR signal stays low in IDLE phase

        # esp_lcd_panel_dev_config_t fields for panel configuration
        panel_config:
          reset_gpio_num: -1                # [IO] Reset GPIO pin (default: -1)
          rgb_ele_order: LCD_RGB_ELEMENT_ORDER_RGB  # [TO_BE_CONFIRMED] RGB element order (default: RGB)
          # Valid values:
          # - LCD_RGB_ELEMENT_ORDER_RGB
          # - LCD_RGB_ELEMENT_ORDER_BGR
          data_endian: LCD_RGB_DATA_ENDIAN_BIG      # 16 位 I80 frame_format：BIG=RGB565_BE，LITTLE=RGB565_LE；swap_color_bytes 会反转结果
          # Valid values:
          # - LCD_RGB_DATA_ENDIAN_BIG
          # - LCD_RGB_DATA_ENDIAN_LITTLE
          bits_per_pixel: 16                # [TO_BE_CONFIRMED] Bits per pixel (default: 16)
          flags:
            reset_active_high: false        # Reset pin active level (default: false)
          # Chip-specific configuration
          vendor_config: null                 # Vendor-specific configuration (default: NULL)

.. _display-lcd-rgb-full:

RGB 完整字段
^^^^^^^^^^^^^^^^

.. code-block:: yaml

    # Example LCD over RGB (esp_lcd_new_rgb_panel), sub_type rgb — no panel IO / chip factory.
    - name: display_lcd
      type: display_lcd
      version: 1.0.0
      sub_type: rgb
      chip: generic_rgb
      config:
        swap_xy: false                      # Swap X/Y coordinates in esp_lcd_panel_swap_xy() after panel init
        mirror_y: false                     # Mirror panel output on Y axis after panel init
        mirror_x: false                     # Mirror panel output on X axis after panel init
        invert_color: false                 # Invert panel colors after panel init (if panel driver supports it)
        need_reset: true                    # Whether to call esp_lcd_panel_reset() during initialization
        bits_per_pixel: 16                  # Application-side frame buffer color depth; IDF v5.x emits this into rgb panel config
        rgb_ele_order: LCD_RGB_ELEMENT_ORDER_RGB  # [TO_BE_CONFIRMED] RGB/BGR byte order expected by panel helper logic
        data_endian: LCD_RGB_DATA_ENDIAN_BIG      # 不用于推导 RGB frame_format，由 RGB 配置决定
        # esp_lcd_rgb_panel_config_t fields
        rgb_panel_config:
          clk_src: LCD_CLK_SRC_DEFAULT      # RGB LCD peripheral clock source (lcd_clock_source_t)
          # Valid values (chip-dependent):
          # - LCD_CLK_SRC_DEFAULT
          # - LCD_CLK_SRC_PLL160M
          # - LCD_CLK_SRC_PLL240M
          # - LCD_CLK_SRC_XTAL
          # - LCD_CLK_SRC_APLL
          data_width: 16                    # Number of RGB data lines wired to the panel, e.g. 8/16/18/24
          # IDF v6+: in/out color formats are emitted into esp_lcd_rgb_panel_config_t.
          # IDF v5.x: bits_per_pixel is emitted instead.
          in_color_format: LCD_COLOR_FMT_RGB565   # IDF v6+: frame buffer storage format consumed by RGB driver
          out_color_format: LCD_COLOR_FMT_RGB565  # IDF v6+: on-wire format expected by LCD panel; default follows input format
          num_fbs: 1                         # Number of full-screen frame buffers allocated by driver; 0/1 means single FB
          bounce_buffer_size_px: 0           # Bounce buffer size in pixels; non-zero enables two internal DMA bounce buffers
          dma_burst_size: 64                 # DMA burst size in bytes; affects memory alignment/bandwidth behavior
          hsync_gpio_num: 44                 # [IO] GPIO used for HSYNC signal
          vsync_gpio_num: 45                 # [IO] GPIO used for VSYNC signal
          de_gpio_num: 43                    # [IO] GPIO used for DE signal; set -1 if panel does not use DE
          pclk_gpio_num: 40                  # [IO] GPIO used for pixel clock (PCLK)
          disp_gpio_num: -1                  # [IO] Optional display enable pin; set -1 if not connected
          data_gpio_nums: [8, 9, 10, 11, 12, 13, 14, 15, 16, 17, 18, 19, 33, 34, 35, 36]  # [IO] RGB data bus GPIOs, ordered from D0 upward
          # Optional IDF v6+ advanced hook. If set, the function must be registered by
          # DEVICE_EXTRA_FUNC_REGISTER(name, func) and handle GET/RELEASE actions.
          user_fbs_func: ""                  # Optional board callback name that provides/reclaims user-owned frame buffers
          timings:
            pclk_hz: 18000000                # [TO_BE_CONFIRMED] Pixel clock frequency in Hz; must satisfy panel timing budget
            h_res: 800                       # [TO_BE_CONFIRMED] Active horizontal resolution in pixels
            v_res: 480                       # [TO_BE_CONFIRMED] Active vertical resolution in lines
            hsync_pulse_width: 1             # [TO_BE_CONFIRMED] HSYNC pulse width, unit: PCLK cycles
            hsync_back_porch: 40             # [TO_BE_CONFIRMED] Horizontal back porch, between HSYNC and active data
            hsync_front_porch: 20            # [TO_BE_CONFIRMED] Horizontal front porch, between active data end and next HSYNC
            vsync_pulse_width: 1             # [TO_BE_CONFIRMED] VSYNC pulse width, unit: lines
            vsync_back_porch: 10             # [TO_BE_CONFIRMED] Vertical back porch, between VSYNC and first active line
            vsync_front_porch: 5             # [TO_BE_CONFIRMED] Vertical front porch, between last active line and next VSYNC
            flags:
              hsync_idle_low: false          # HSYNC idle polarity: false=idle high, true=idle low
              vsync_idle_low: false          # VSYNC idle polarity: false=idle high, true=idle low
              de_idle_high: false            # DE idle polarity: false=idle low, true=idle high
              pclk_active_neg: true          # Sample/launch pixel data on falling edge of PCLK when true
              pclk_idle_high: false          # Keep PCLK at high level during idle when true
          flags:
            disp_active_low: false           # disp_gpio_num active level: false=high turns panel on, true=low turns panel on
            refresh_on_demand: false         # Disable continuous streaming; refresh only on draw_bitmap/explicit refresh
            fb_in_psram: true                # Prefer allocating frame buffers in PSRAM when available
            double_fb: false                 # Convenience flag for two driver-owned frame buffers; conflicts with no_fb
            no_fb: false                     # Driver does not allocate frame buffer; requires bounce buffer callback workflow
            bb_invalidate_cache: false       # In bounce-buffer mode, invalidate cache after DMA reads; can be unsafe with concurrent writers

.. _display-lcd-rgb-3wire-spi-full:

RGB + 3-wire SPI 完整字段
^^^^^^^^^^^^^^^^^^^^^^^^^^^^^

.. code-block:: yaml

    # Example LCD over RGB with 3-wire SPI initialization IO, sub_type rgb_3wire_spi.
    # The 3-wire SPI IO sends LCD controller commands/parameters only; RGB transfers pixel data.
    - name: display_lcd
      type: display_lcd
      version: 1.0.0
      sub_type: rgb_3wire_spi                # RGB pixel bus plus 3-wire SPI command/init IO
      chip: generic_rgb_3wire_spi            # [TO_BE_CONFIRMED] LCD chip type, e.g., gc9503/st7701/nv3052
      dependencies:
        espressif/esp_lcd_panel_io_additions: "*"  # Provides esp_lcd_new_panel_io_3wire_spi()
        espressif/esp_lcd_generic: "*"             # [TO_BE_CONFIRMED] Replace with the real LCD chip component
      config:
        swap_xy: false                      # Swap X/Y coordinates after panel init if the chip driver supports it
        mirror_y: false                     # Mirror panel output on Y axis after panel init if supported
        mirror_x: false                     # Mirror panel output on X axis after panel init if supported
        invert_color: false                 # Invert panel colors after init if supported
        need_reset: true                    # Whether to call esp_lcd_panel_reset() during device initialization
        bits_per_pixel: 16                  # Application-side frame buffer color depth; IDF v5.x may emit this into RGB config
        rgb_ele_order: LCD_RGB_ELEMENT_ORDER_RGB  # RGB/BGR byte order used by common panel helper logic
        data_endian: LCD_RGB_DATA_ENDIAN_BIG      # 不用于推导 RGB + 3-wire SPI frame_format，由 RGB 配置决定

        # esp_lcd_panel_io_3wire_spi_config_t fields for the low-speed LCD command/init interface.
        io_3wire_spi_config:
          io_expander_name: ""              # Optional bmgr gpio_expander device name; empty when CS/SCL/SDA are direct GPIOs
          line_config:
            cs_io_type: IO_TYPE_GPIO        # CS line source: IO_TYPE_GPIO or IO_TYPE_EXPANDER
            cs_gpio_num: -1                 # [IO] SoC GPIO for CS when cs_io_type is IO_TYPE_GPIO
            cs_expander_pin: -1             # IO expander pin for CS when cs_io_type is IO_TYPE_EXPANDER
            scl_io_type: IO_TYPE_GPIO       # SCL/SCK line source: IO_TYPE_GPIO or IO_TYPE_EXPANDER
            scl_gpio_num: -1                # [IO] SoC GPIO for SCL/SCK when scl_io_type is IO_TYPE_GPIO
            scl_expander_pin: -1            # IO expander pin for SCL/SCK when scl_io_type is IO_TYPE_EXPANDER
            sda_io_type: IO_TYPE_GPIO       # SDA/MOSI line source: IO_TYPE_GPIO or IO_TYPE_EXPANDER
            sda_gpio_num: -1                # [IO] SoC GPIO for SDA/MOSI when sda_io_type is IO_TYPE_GPIO
            sda_expander_pin: -1            # IO expander pin for SDA/MOSI when sda_io_type is IO_TYPE_EXPANDER
          expect_clk_speed: 500000          # Expected bit-banged clock in Hz; max is PANEL_IO_3WIRE_SPI_CLK_MAX
          spi_mode: 0                       # SPI mode 0~3; select according to LCD IC sampling edge/strap mode
          lcd_cmd_bytes: 1                  # Bytes per LCD command package, valid range 1~4
          lcd_param_bytes: 1                # Bytes per LCD parameter package, valid range 1~4
          flags:
            use_dc_bit: true                # Prefix each command/data package with an in-band D/C bit
            dc_zero_on_data: false          # false: D/C=0 command and D/C=1 data; true reverses that mapping
            lsb_first: false                # false sends MSB first; true sends LSB first
            cs_high_active: false           # false means CS active low; true means CS active high
            del_keep_cs_inactive: true      # Keep CS inactive on panel IO delete; SCL/SDA are still reset/released

        # esp_lcd_rgb_panel_config_t fields for the RGB pixel data interface.
        rgb_panel_config:
          clk_src: LCD_CLK_SRC_DEFAULT      # RGB LCD peripheral clock source (lcd_clock_source_t)
          # Valid values (chip-dependent):
          # - LCD_CLK_SRC_DEFAULT
          # - LCD_CLK_SRC_PLL160M
          # - LCD_CLK_SRC_PLL240M
          # - LCD_CLK_SRC_XTAL
          # - LCD_CLK_SRC_APLL
          data_width: 16                    # Number of RGB data lines wired to the panel, e.g., 8/16/18/24
          in_color_format: LCD_COLOR_FMT_RGB565   # IDF v6+: frame buffer storage format consumed by RGB driver
          out_color_format: LCD_COLOR_FMT_RGB565  # IDF v6+: on-wire RGB format expected by the panel
          num_fbs: 1                        # Number of full-screen frame buffers allocated by driver; 0/1 means single FB
          bounce_buffer_size_px: 0          # Bounce buffer size in pixels; non-zero enables internal DMA bounce buffers
          dma_burst_size: 64                # DMA burst size in bytes; affects memory alignment/bandwidth behavior
          hsync_gpio_num: -1                # [IO] GPIO used for HSYNC signal
          vsync_gpio_num: -1                # [IO] GPIO used for VSYNC signal
          de_gpio_num: -1                   # [IO] GPIO used for DE signal; set -1 if panel does not use DE
          pclk_gpio_num: -1                 # [IO] GPIO used for pixel clock (PCLK)
          disp_gpio_num: -1                 # [IO] Optional display enable pin; set -1 if not connected
          data_gpio_nums: [-1, -1, -1, -1, -1, -1, -1, -1, -1, -1, -1, -1, -1, -1, -1, -1]  # [IO] RGB data bus GPIOs, D0 upward
          user_fbs_func: ""                 # Optional IDF v6+ DEVICE_EXTRA_FUNC_REGISTER callback for user-owned RGB frame buffers
          timings:
            pclk_hz: 16000000               # [TO_BE_CONFIRMED] Pixel clock frequency in Hz; must satisfy panel timing budget
            h_res: 480                      # [TO_BE_CONFIRMED] Active horizontal resolution in pixels
            v_res: 480                      # [TO_BE_CONFIRMED] Active vertical resolution in lines
            hsync_pulse_width: 10           # [TO_BE_CONFIRMED] HSYNC pulse width, unit: PCLK cycles
            hsync_back_porch: 10            # [TO_BE_CONFIRMED] Horizontal back porch, between HSYNC and active data
            hsync_front_porch: 20           # [TO_BE_CONFIRMED] Horizontal front porch, between active data end and next HSYNC
            vsync_pulse_width: 10           # [TO_BE_CONFIRMED] VSYNC pulse width, unit: lines
            vsync_back_porch: 10            # [TO_BE_CONFIRMED] Vertical back porch, between VSYNC and first active line
            vsync_front_porch: 10           # [TO_BE_CONFIRMED] Vertical front porch, between last active line and next VSYNC
            flags:
              hsync_idle_low: false         # HSYNC idle polarity: false=idle high, true=idle low
              vsync_idle_low: false         # VSYNC idle polarity: false=idle high, true=idle low
              de_idle_high: false           # DE idle polarity: false=idle low, true=idle high
              pclk_active_neg: false        # Sample/launch pixel data on falling edge of PCLK when true
              pclk_idle_high: false         # Keep PCLK at high level during idle when true
          flags:
            disp_active_low: false          # disp_gpio_num active level: false=high turns panel on, true=low turns panel on
            refresh_on_demand: false        # Disable continuous streaming; refresh only on draw_bitmap/explicit refresh
            fb_in_psram: true               # Prefer allocating frame buffers in PSRAM when available
            double_fb: false                # Convenience flag for two driver-owned frame buffers; conflicts with no_fb
            no_fb: false                    # Driver does not allocate frame buffer; requires bounce buffer callback workflow
            bb_invalidate_cache: false      # In bounce-buffer mode, invalidate cache after DMA reads

        # esp_lcd_panel_dev_config_t fields passed to the LCD chip factory.
        lcd_panel_config:
          reset_gpio_num: -1                # [IO] Reset GPIO pin; set -1 if reset is not connected to a SoC GPIO
          rgb_ele_order: LCD_RGB_ELEMENT_ORDER_RGB  # RGB/BGR element order for LCD controller command setup
          data_endian: LCD_RGB_DATA_ENDIAN_BIG      # 不决定生成的 RGB + 3-wire SPI frame_format
          bits_per_pixel: 18                # [TO_BE_CONFIRMED] LCD controller pixel width, e.g., GC9503 often uses 18
          flags:
            reset_active_high: false        # Reset pin active level: false=active low, true=active high
          vendor_config: NULL               # NULL lets bmgr pass rgb_panel_config as vendor_config by default
          auto_del_panel_io: false          # If chip driver supports it, delete 3-wire panel IO after init; GPIO expander is not deleted

.. _display-lcd-parlio-full:

PARLIO 完整字段
^^^^^^^^^^^^^^^^^^^

.. code-block:: yaml

    # Example LCD over PARLIO (esp_lcd_new_panel_io_parl), sub_type parlio — no spi_master peripheral.
    # io_parl_config maps to esp_lcd_panel_io_parl_config_t (components/esp_lcd/include/esp_lcd_io_parl.h).
    - name: display_lcd
      type: display_lcd
      version: 1.0.0
      sub_type: parlio
      chip: ili9341                           # [TO_BE_CONFIRMED] must match lcd_panel_factory_entry_t + driver
      dependencies:
        espressif/esp_lcd_ili9341: "*"        # [TO_BE_CONFIRMED]
      config:
        swap_xy: false
        mirror_y: false
        mirror_x: false
        x_max: 284                            # [TO_BE_CONFIRMED] Horizontal resolution
        y_max: 240                            # [TO_BE_CONFIRMED] Vertical resolution
        invert_color: false                   # Invert color flag (default: false)
        need_reset: true                      # Whether to reset the LCD panel during initialization (default: true)
        # dev_display_lcd_parlio_sub_config_t fields for Parlio communication
        io_parl_config:
          dc_gpio_num: 4                      # [IO] GPIO used for D/C line
          clk_gpio_num: 5                     # [IO] GPIO used for CLK line
          cs_gpio_num: 6                      # [IO] GPIO used for CS line
          # GPIOs used for data lines (ESP_PARLIO_LCD_WIDTH_MAX == 8); 1-line SPI uses index 0 only, rest -1
          data_gpio_nums: [7, -1, -1, -1, -1, -1, -1, -1]                      # [IO] GPIOs used for data lines
          data_width: 1                       # [TO_BE_CONFIRMED] 1 (SPI) or 8 (I80); must match wiring
          pclk_hz: 40000000                   # [TO_BE_CONFIRMED] Frequency of pixel clock
          clk_src: PARLIO_CLK_SRC_DEFAULT     # Clock source for the Parlio peripheral (parlio_clock_source_t)
          # Valid values (chip-dependent):
          # - PARLIO_CLK_SRC_DEFAULT
          # - PARLIO_CLK_SRC_XTAL
          # - PARLIO_CLK_SRC_PLL_F96M
          # - PARLIO_CLK_SRC_PLL_F160M
          # - PARLIO_CLK_SRC_PLL_F240M
          # - PARLIO_CLK_SRC_RC_FAST
          # - PARLIO_CLK_SRC_EXTERNAL
          max_transfer_bytes: 11360           # [TO_BE_CONFIRMED] >= largest color transfer; too small breaks DMA path
          dma_burst_size: 32                  # DMA burst size, in bytes
          trans_queue_depth: 10               # Transaction queue size; larger queue, higher throughput
          lcd_cmd_bits: 8                     # Bit-width of LCD command (default: 8)
          lcd_param_bits: 8                   # Bit-width of LCD parameter (default: 8)
          dc_levels:
            dc_cmd_level: 0                   # Level of DC line in CMD phase (default: 0; typical SPI LCD)
            dc_data_level: 1                  # Level of DC line in DATA phase (default: 1)
          flags:
            # If set, high CS selects device; otherwise CS is low-active
            cs_active_high: false
        lcd_panel_config:
          reset_gpio_num: -1                  # Reset GPIO pin (default: -1); else pin [IO]
          rgb_ele_order: LCD_RGB_ELEMENT_ORDER_RGB  # [TO_BE_CONFIRMED] RGB element order (default: RGB)
          # Valid values:
          # - LCD_RGB_ELEMENT_ORDER_RGB
          # - LCD_RGB_ELEMENT_ORDER_BGR
          data_endian: LCD_RGB_DATA_ENDIAN_LITTLE  # 不推导 PARLIO frame_format，需要时设置 config.frame_format
          # Valid values:
          # - LCD_RGB_DATA_ENDIAN_BIG
          # - LCD_RGB_DATA_ENDIAN_LITTLE
          bits_per_pixel: 16                    # [TO_BE_CONFIRMED] Bits per pixel (default: 16)
          flags:
            reset_active_high: false             # Reset pin active level (default: false)
          vendor_config: null

.. _display-lcd-deps:

组件依赖
------------

使用芯片驱动组件的 ``display_lcd`` 设备需要在 ``dependencies`` 中声明 LCD 芯片驱动组件。模板使用 ``espressif/esp_lcd_generic``、``espressif/esp_lcd_ili9341``、``espressif/esp_lcd_ek79007`` 作为占位或板级示例，实际组件名与版本应与 ``chip`` 及板级 ``setup_device.c`` 中注册的工厂函数一致。

``rgb_3wire_spi`` 额外依赖 ``espressif/esp_lcd_panel_io_additions`` 提供 3-wire SPI panel IO。纯 ``rgb`` 路径直接创建 RGB panel，无需 LCD 芯片 factory 组件。

.. _display-lcd-peripherals:

依赖外设
------------

.. list-table::
   :header-rows: 1

   * - peripheral type
     - role / format
     - 必选性
     - 用途
   * - ``dsi``
     - 无
     - ``dsi`` 模式必选
     - MIPI DSI 数据接口
   * - ``ldo``
     - 无
     - ``dsi`` 模式必选
     - MIPI 供电管理
   * - ``spi``
     - 无
     - ``spi`` 模式必选
     - SPI panel IO
   * - ``gpio_expander``
     - 设备句柄
     - ``rgb_3wire_spi`` 使用扩展 IO 初始化线时需要
     - 提供 3-wire SPI 的 CS、SCL 或 SDA 线

.. _display-lcd-code:

参考代码
------------

- ``esp_board_manager/test_apps/main/test_dev_lcd_init.c``：获取 ``display_lcd`` 设备句柄并初始化 LVGL 显示路径。
- ``esp_board_manager/test_apps/main/test_dev_lcd_lvgl.c``：LVGL 菜单显示示例。
- ``esp_board_manager/devices/dev_display_lcd/dev_display_lcd_sub_dsi.c``：DSI 子类型初始化实现。
- ``esp_board_manager/devices/dev_display_lcd/dev_display_lcd_sub_spi.c``：SPI 子类型初始化实现。
- ``esp_board_manager/devices/dev_display_lcd/dev_display_lcd_sub_i80.c``：I80 子类型初始化实现。
- ``esp_board_manager/devices/dev_display_lcd/dev_display_lcd_sub_rgb.c``：RGB 子类型初始化实现。
- ``esp_board_manager/devices/dev_display_lcd/dev_display_lcd_sub_rgb_3wire_spi.c``：RGB + 3-wire SPI 子类型初始化实现。
- ``esp_board_manager/devices/dev_display_lcd/dev_display_lcd_sub_parlio.c``：PARLIO 子类型初始化实现。

.. _display-lcd-boards:

板级参考
------------

- ``esp_boards/esp32_p4_function_ev_board/board_devices.yaml``：``dsi`` 屏配置。
- ``esp_boards/esp32_p4_function_ev_board/board_peripherals.yaml``：``dsi`` 和 ``ldo`` 外设配置。
- ``esp_boards/esp32_p4_function_ev_board/setup_device.c``：DSI panel 工厂函数。
- ``esp_boards/esp32_s3_korvo_2_3/board_devices.yaml``：``spi`` 屏配置。
- ``esp_boards/esp32_s3_korvo_2_3/board_peripherals.yaml``：SPI 外设配置。
- ``esp_boards/esp32_s3_lcd_ev_board/board_devices.yaml``：``rgb_3wire_spi`` 屏配置。
- ``esp_boards/esp32_s3_lcd_ev_board/sub_board_800_480_lcd/panel_800_480_lcd.yaml``：``rgb`` 屏 amend 配置。

.. _display-lcd-notes:

注意事项
------------

- ``chip``、``dependencies`` 与板级工厂函数必须匹配同一颗 LCD 控制器；否则设备虽可创建 panel IO，但 panel 初始化命令与实际屏幕控制器不一致。
- ``x_max``、``y_max``、``video_timing``、``timings``、像素格式与 ``bits_per_pixel`` 应来自屏幕规格书或板级已验证配置。
- ``rgb_3wire_spi`` 使用 ``IO_TYPE_EXPANDER`` 时，``io_expander_name`` 必须引用已初始化的 ``gpio_expander`` 设备。
- 修改 LCD 设备、显示外设或工厂函数后，需重新执行 ``idf.py bmgr -b <board>``。

.. _display-lcd-frame-format:

帧格式
------------

``config.frame_format`` 可选，用于覆盖生成设备配置中记录的帧格式。支持 ``RGB565_LE``、``RGB565_BE``、``BGR888`` 和 ``RGB888``。覆盖值与自动推导值不同的时候，BMGR 保留显式值并输出警告。

未设置覆盖值时，BMGR 按以下规则推导：

- ``dsi``：从 ``dpi_config.in_color_format`` 推导；两者同时存在时，它覆盖 ``pixel_format``。``RGB565`` 对应 ``RGB565_LE``。``RGB888`` 在 ESP-IDF v6 及以上对应 ``BGR888``，在 ESP-IDF v5 对应 ``RGB888``。其他格式为未知。
- ``rgb`` 与 ``rgb_3wire_spi``：在 ESP-IDF v6 及以上，从 ``rgb_panel_config.in_color_format`` 按相同规则推导。在 ESP-IDF v5，16 位 ``bits_per_pixel`` 对应 ``RGB565_LE``，其他值为未知。
- ``spi`` 与 ``i80``：16 位屏幕使用显式设置的 ``lcd_panel_config.data_endian`` 或 ``panel_config.data_endian``；大端对应 ``RGB565_BE``，小端对应 ``RGB565_LE``。未设置时，BMGR 假定 ``RGB565_BE``。``i80`` 模式中 ``swap_color_bytes`` 会反转结果。SPI 或 I80 的 ``lsb_first``，以及 I80 的 ``reverse_color_bits`` 会导致自动推导结果为未知。
- ``parlio`` 没有自动推导；应用需要已知格式时，设置 ``config.frame_format``。

因此，``data_endian`` 仅是 16 位 SPI 和 I80 面板的帧格式输入，不决定 DSI、RGB、RGB + 3-wire SPI 或 PARLIO 的帧格式。

.. _display-lcd-factory:

工厂函数
------------

所有非纯 ``rgb`` 路径都必须在板级 ``setup_device.c`` 中实现匹配的工厂函数。``spi``、``i80``、``parlio`` 与 ``rgb_3wire_spi`` 无条件调用 ``lcd_panel_factory_entry_t``。``dsi`` 无条件调用 ``lcd_dsi_panel_factory_entry_t``。纯 ``rgb`` 路径直接创建 RGB panel，不调用任何工厂函数。

函数签名为：

.. code-block:: c

   esp_err_t lcd_panel_factory_entry_t(esp_lcd_panel_io_handle_t io,
                                       const esp_lcd_panel_dev_config_t *panel_dev_config,
                                       esp_lcd_panel_handle_t *ret_panel)

DSI 使用以下签名：

.. code-block:: c

   esp_err_t lcd_dsi_panel_factory_entry_t(esp_lcd_dsi_bus_handle_t dsi_handle,
                                           dev_display_lcd_config_t *lcd_cfg,
                                           dev_display_lcd_handles_t *lcd_handles)

对应工厂函数须声明为弱符号。每个可选芯片驱动头文件及依赖它的工厂函数须置于同一 ``__has_include`` / ``HAS_*`` 条件编译块。这样下游通过 ``gen_skip`` 去掉设备，或通过 amend 移除组件依赖后，板级源码仍可编译。完整约定见 :doc:`/programming-guide/board-directory`。

最小实现示例：

.. code-block:: c

   #if __has_include(<esp_lcd_ili9341.h>)
   #define HAS_ILI9341 1
   #include "esp_lcd_ili9341.h"
   #endif
   #if defined(HAS_ILI9341)
   __attribute__((weak)) esp_err_t lcd_panel_factory_entry_t(esp_lcd_panel_io_handle_t io,
                                                            const esp_lcd_panel_dev_config_t *panel_dev_config,
                                                            esp_lcd_panel_handle_t *ret_panel)
   {
       return esp_lcd_new_panel_ili9341(io, panel_dev_config, ret_panel);
   }
   #endif

DSI 工厂函数接收 DSI 总线以及 BMGR 配置和句柄，例如：

.. code-block:: c

   #if __has_include(<esp_lcd_ek79007.h>)
   #define HAS_EK79007 1
   #include "esp_lcd_ek79007.h"
   #endif
   #if defined(HAS_EK79007)
   __attribute__((weak)) esp_err_t lcd_dsi_panel_factory_entry_t(
           esp_lcd_dsi_bus_handle_t dsi_handle, dev_display_lcd_config_t *lcd_cfg,
           dev_display_lcd_handles_t *lcd_handles)
   {
       ek79007_vendor_config_t vendor_config = {
           .mipi_config = {
               .dsi_bus = dsi_handle,
               .dpi_config = &lcd_cfg->sub_cfg.dsi.dpi_config,
           },
       };
       esp_lcd_panel_dev_config_t panel_config = {
           .reset_gpio_num = lcd_cfg->sub_cfg.dsi.reset_gpio_num,
           .rgb_ele_order = lcd_cfg->rgb_ele_order,
           .bits_per_pixel = lcd_cfg->bits_per_pixel,
           .data_endian = lcd_cfg->data_endian,
           .vendor_config = &vendor_config,
       };
       return esp_lcd_new_panel_ek79007(lcd_handles->io_handle, &panel_config,
                                        &lcd_handles->panel_handle);
   }
   #endif

``rgb`` 与 ``rgb_3wire_spi`` 在 ESP-IDF v6.0 及以上可通过 ``user_fbs_func`` 提供用户管理的帧缓冲区。该字段不是函数指针，而是通过 ``DEVICE_EXTRA_FUNC_REGISTER`` 注册的板级回调名称。配置写法与回调示例见 :ref:`display-lcd-rgb-user-fbs`。

.. _display-lcd-debug:

调试技巧
------------

.. _display-lcd-partial-refresh-align:

QSPI/SPI 部分刷新窗口对齐
^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^

现象
~~~~~~

全屏刷新或整行刷新在物理屏上显示正常。局部脏区刷新（例如标签、按钮或模态遮罩）在物理屏上出现约 45° 的斜向错位或撕裂（\ ``////``\ ）。软件侧阴影帧缓冲（shadow framebuffer）截图仍然正常。

原因
~~~~~~

部分 SPI/QSPI LCD 控制器要求显存的局部写入窗口按指定粒度对齐起点和尺寸。列地址命令 ``0x2A``\ （CASET）和行地址命令 ``0x2B``\ （RASET）设置写入窗口，两个轴的对齐粒度可以不同。如果窗口宽度与每行收到的像素数不一致，物理屏上的像素会逐行偏移。软件侧阴影帧缓冲仍按逻辑坐标保存像素。

处理方法
~~~~~~~~~~~~

按面板要求设置 ``area_align_x`` 和 ``area_align_y``\ 。图形库绘制像素前，按配置将待刷新区域扩大到对齐边界。字段约束见 :ref:`display-lcd-area-config`\ ，LVGL 实现见 ``esp_board_manager/examples/display_lvgl``\ 。

例如，ESP-Mosaico 的 CO5300 面板配置为横向 4 像素、纵向 2 像素对齐。LVGL 的区域包含两个端点，因此从 (5, 3) 到 (10, 8) 的区域应扩展到 (4, 2) 至 (11, 9)。使用 ``esp_lvgl_adapter`` 时，通过 ``esp_lv_adapter_set_area_rounder_cb`` 注册回调。使用 ``esp_lvgl_port`` 时，设置 ``lvgl_port_display_cfg_t.rounder_cb``\ 。

.. _display-lcd-api:

API 参考
----------

使用 :cpp:func:`esp_board_manager_get_device_handle` 获取设备句柄，句柄类型为 ``dev_display_lcd_handles_t``：

.. code-block:: c

   typedef struct {
       esp_lcd_panel_io_handle_t  io_handle;     /*!< LCD panel IO handle */
       esp_lcd_panel_handle_t     panel_handle;  /*!< LCD panel device handle */
       /* RGB/RGB_3WIRE_SPI + IDF v6+ only: */
       /* void *rgb_user_fbs[ESP_RGB_LCD_PANEL_MAX_FB_NUM]; */
   } dev_display_lcd_handles_t;

``io_handle`` 在 RGB 接口下为 ``NULL``（RGB 无独立 panel IO）。RGB 和 RGB_3WIRE_SPI 子类型在 IDF v6+ 下额外提供 ``rgb_user_fbs`` 数组，用于存放板级提供的帧缓冲区指针。

相关声明位于 ``esp_board_manager/devices/dev_display_lcd/dev_display_lcd.h``。
