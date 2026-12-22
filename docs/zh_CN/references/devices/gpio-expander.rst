GPIO 扩展器 gpio_expander
=========================

:link_to_translation:`en:[English]`

.. _gpio-expander-intro:

简介
------

``gpio_expander`` 设备配置通过 I2C 连接的 IO 扩展芯片。板级代码或其他设备可使用设备句柄的 ``expander_handle`` 成员调用驱动 API，设置扩展引脚的方向、电平或上下拉。

该类型适用于板上 GPIO 数量不足，或 LCD 初始化线、按键、电源控制脚接在 IO 扩展芯片上的场景。

.. _gpio-expander-usage-modes:

支持的使用模式
---------------------

``gpio_expander`` 当前只有 I2C IO 扩展一种使用模式：

- :ref:`gpio-expander-i2c`

.. _gpio-expander-min-config:

最小配置
------------

.. _gpio-expander-i2c:

I2C IO 扩展
^^^^^^^^^^^^^

完整字段见 :ref:`gpio-expander-i2c-full`。

``board_peripherals.yaml`` 至少需要一个 ``i2c`` master 外设。

``board_devices.yaml``：

.. code-block:: yaml

    devices:
      - name: gpio_expander
        chip: tca9554                     # [TO_BE_CONFIRMED] IO expander chip
        type: gpio_expander
        dependencies:
          espressif/esp_io_expander_tca9554: "*"  # [TO_BE_CONFIRMED]
        config:
          max_pins: 8
          output_io_mask: [1, 2, 3]
          output_io_level_mask: [1, 1, 0]
          input_io_mask: NULL
        peripherals:
          - i2c_name: i2c_master
            i2c_addr: [0x70, 0x7A]        # [TO_BE_CONFIRMED]

``gpio_expander`` 初始化时将 ``i2c_addr`` 中的 8 位写地址依次右移一位，再探测 I2C 总线。探测到首个响应后，BMGR 将该 7 位地址传给芯片工厂函数。工厂函数创建驱动后，BMGR 应用引脚方向、初始输出电平，以及已配置的输出模式和上下拉设置。BMGR 会将匹配的 8 位地址发布给同一 I2C 总线上的其他设备使用。

GPIO API 映射
--------------------------------------------------

将 ``config.gpio_mapping.enabled`` 设置为 ``true``，并启用 ``CONFIG_IO_EXPANDER_ENABLE_GPIO_API_WRAPPER``，即可通过上游封装的 ESP-IDF GPIO API 访问扩展引脚。可选字段 ``start_io_num`` 指定第一个虚拟 GPIO 编号，必须大于或等于目标芯片的 ``GPIO_NUM_MAX``，省略时使用 ``GPIO_NUM_MAX``。扩展器引脚 N 对应 ``start_io_num + N``。映射范围由驱动的 ``io_count`` 决定，不随输入、输出引脚列表缩减，多个映射范围不得重叠。

BMGR 在扩展器配置完成后注册映射，在删除句柄前移除映射。使用虚拟 GPIO 前必须初始化扩展器；使用这些引脚的设备可通过 ``depends_on`` 声明对扩展器的依赖。``esp_board_manager_init()`` 先初始化外设、再初始化设备，因此普通 GPIO 外设不能在扩展器映射建立前配置这些引脚。

``gpio_config()`` 使用 64 位引脚掩码，只能表达小于 64 的引脚编号。编号大于或等于 64 时，使用 ``gpio_set_direction()`` 和 ``gpio_set_level()`` 等单引脚 API。可用操作限于上游 GPIO wrapper 支持的 API，不包括中断和 GPIO matrix 路由。

映射引脚可以配置为普通 ``gpio`` 外设，例如绑定到 audio codec 的 ``pa_name``。该外设需设置 ``init_skip: true``，使用它的设备需在 ``depends_on`` 中声明扩展器，使外设获取发生在映射注册之后。对于编号大于或等于 ``GPIO_NUM_MAX`` 的引脚，GPIO 外设初始化仅创建句柄，跳过 ``mode``、上下拉、中断和 ``default_level`` 配置。引脚配置由扩展器的输入、输出掩码及电平配置或板级 setup 代码完成。编号大于或等于 64 时，解析器输出警告，并保存独立引脚编号，不生成 GPIO 配置位掩码。使用该引脚的驱动也需支持虚拟编号；codec PA 绑定要求 codec GPIO 接口对虚拟引脚跳过掩码配置。生成阶段依据已启用映射的 ``start_io_num`` 和 ``max_pins`` 校验这类 GPIO 外设；I2C、I2S 等外设的信号引脚仍要求主控原生 GPIO。启用映射时，BMGR 要求 ``max_pins`` 与驱动的 ``io_count`` 相等，确保生成校验与运行时映射范围一致。

Audio codec 的 ``pa_name`` 和 ``reset_name`` 绑定使用 ``int16_t`` 保存引脚编号，接受 0 到 32767。生成阶段拒绝这些绑定中超出范围的虚拟 GPIO 编号。

.. _gpio-expander-full-fields:

完整字段
------------

.. _gpio-expander-i2c-full:

I2C IO 扩展完整字段
^^^^^^^^^^^^^^^^^^^^^^^^^

PI4IOE5V6408 示例包含输出模式和上下拉配置。

.. code-block:: yaml

    # Example board_devices.yaml configuration for an IO expander
    # Set the I2C address and pin assignments to match the board wiring.

    - name: gpio_expander                    # The name of the device, must be unique
      chip: pi3ioe                           # [TO_BE_CONFIRMED] PI4IOE5V6408 in this example
      type: gpio_expander                    # The type of the device
      dependencies:
        espressif/esp_io_expander_pi4ioe5v6408: "*"  # [TO_BE_CONFIRMED] Match the chip and factory
      config:
        max_pins: 8                          # Pin count (1 to 32, default 8). Must not exceed the driver's io_count.
                                             # Must match the driver's io_count when mapping is enabled.
        gpio_mapping:
          enabled: false                     # Optional, default false. Enabling requires IO_EXPANDER_ENABLE_GPIO_API_WRAPPER=y.
          start_io_num: 64                   # Optional, defaults to GPIO_NUM_MAX. Must be >= GPIO_NUM_MAX.
                                             # Maps the handle's io_count pins consecutively. Ranges must not overlap.
                                             # gpio_config uses a 64-bit mask. Use single-pin APIs for GPIO >= 64.
        # Each pin list uses distinct integer pin numbers from 0 to max_pins - 1.
        output_io_mask: [1, 2, 3]            # Output pins.
        output_io_level_mask: [1, 1, 0]      # One level per output pin in the same order (0 = low, 1 = high).
        output_io_mode_mask: [0, 0, 0]       # Optional. When set, one mode per output pin in the same order.
                                             # 0 = push-pull, 1 = open-drain. Omit to keep the driver's mode.
        io_pullup_list: [4]                  # Optional. Pins with pull-up enabled.
        io_pulldown_list: [5]                # Optional. Pins with pull-down enabled, disjoint from io_pullup_list.
        input_io_mask: [4, 5]                # Optional. Input pins, disjoint from output_io_mask. Use [] or NULL if unused.
      peripherals:
        - i2c_name: i2c_master               # I2C master peripheral used by the IO expander.
          i2c_addr: [0x86]                   # [TO_BE_CONFIRMED] One or two 8-bit I2C write addresses.
                                             # Each address must be even and in the range 0x02 to 0xFE.

.. _gpio-expander-deps:

组件依赖
------------

在 ``dependencies`` 中声明与 ``chip`` 和 ``io_expander_factory_entry_t`` 匹配的驱动组件。TCA9554 最小示例使用 ``espressif/esp_io_expander_tca9554``\ 。PI4IOE5V6408 完整示例使用 ``espressif/esp_io_expander_pi4ioe5v6408``\ 。

.. _gpio-expander-peripherals:

依赖外设
------------

.. list-table::
   :header-rows: 1

   * - peripheral type
     - role / format
     - 必选性
     - 用途
   * - ``i2c``
     - ``master``
     - 必选
     - IO 扩展芯片通信

.. _gpio-expander-code:

参考代码
------------

- ``esp_board_manager/test_apps/main/test_dev_gpio_expander.c``：获取 ``gpio_expander`` 配置和句柄，并打印 IO 扩展状态。
- ``esp_board_manager/devices/dev_gpio_expander/dev_gpio_expander.c``：I2C 地址探测、IO 方向和电平初始化实现。

.. _gpio-expander-boards:

板级参考
------------

- ``esp_boards/esp32_s3_korvo_2_3/board_devices.yaml``：``gpio_expander`` 配置。
- ``esp_boards/esp32_s3_korvo_2_3/board_peripherals.yaml``：I2C 外设配置。
- ``esp_boards/esp32_s3_korvo_2_3/setup_device.c``：IO 扩展工厂函数。
- ``esp_boards/esp32_s3_lcd_ev_board/board_devices.yaml``：``gpio_expander`` 与 ``rgb_3wire_spi`` LCD 同板配置。
- ``m5stack_boards/m5stack_tab5/board_devices.yaml`` 和 ``m5stack_boards/m5stack_tab5/setup_device.c``\ ：PI4IOE5V6408 设备配置和工厂函数实现。
- ``m5stack_boards/m5stack_cores3/board_devices.yaml``：``gpio_expander`` 配置。

.. _gpio-expander-notes:

注意事项
------------

- 芯片驱动支持输出模式或上下拉设置时，才填写对应的 ``output_io_mode_mask``\ 、\ ``io_pullup_list`` 或 ``io_pulldown_list``\ 。
- 被其他设备引用的扩展 IO 需要在使用方初始化前可用。
- 修改 IO 扩展设备或 I2C 外设配置后，需要重新执行 ``idf.py bmgr -b <board>``。

.. _gpio-expander-factory:

工厂函数
------------

工程需要提供 ``io_expander_factory_entry_t``，由 BMGR 在创建 IO 扩展设备时回调，用于根据芯片组件创建 ``esp_io_expander_handle_t``。``dependencies`` 中的组件须与 ``chip`` 及该工厂函数匹配。函数签名为：

.. code-block:: c

   esp_err_t io_expander_factory_entry_t(i2c_master_bus_handle_t i2c_handle,
                                         const uint16_t dev_addr,
                                         esp_io_expander_handle_t *handle_ret)

板级实现须将该函数声明为弱符号 ``__attribute__((weak))``，并用 ``__has_include`` 包裹芯片驱动头文件与函数体。下游通过 ``gen_skip`` 去掉该设备，或通过 amend 替换工厂函数后，板级源码仍可编译。完整约定见 :doc:`/programming-guide/board-directory`。

最小实现示例：

.. code-block:: c

   #if __has_include(<esp_io_expander_tca9554.h>)
   #include "esp_io_expander_tca9554.h"

   __attribute__((weak)) esp_err_t io_expander_factory_entry_t(i2c_master_bus_handle_t i2c_handle,
                                                              const uint16_t dev_addr,
                                                              esp_io_expander_handle_t *handle_ret)
   {
       return esp_io_expander_new_i2c_tca9554(i2c_handle, dev_addr, handle_ret);
   }
   #endif  /* __has_include(<esp_io_expander_tca9554.h>) */

.. _gpio-expander-debug:

调试技巧
------------

.. _gpio-expander-api:

API 参考
----------

调用 :cpp:func:`esp_board_manager_get_device_handle` 时，使用 ``void *`` 变量接收指向 ``dev_gpio_expander_handles_t`` 的指针。调用 IO 扩展器驱动 API 时，传入该结构中类型为 ``esp_io_expander_handle_t`` 的 ``expander_handle`` 成员。

应用从 BMGR 借用这两个句柄，并在开始反初始化前停止使用。如果清理失败，请丢弃两个句柄，重启后再使用扩展器。

名为 ``gpio_expander`` 的设备初始化成功后，调用 ``print_gpio_expander_state()`` 读取并记录引脚状态。

.. code-block:: c

    #include "dev_gpio_expander.h"
    #include "esp_board_manager.h"
    #include "esp_io_expander.h"

    esp_err_t print_gpio_expander_state(void)
    {
        void *raw = NULL;
        esp_err_t ret = esp_board_manager_get_device_handle("gpio_expander", &raw);
        if (ret != ESP_OK) {
            return ret;
        }

        const dev_gpio_expander_handles_t *handles = raw;
        if (handles == NULL || handles->expander_handle == NULL) {
            return ESP_ERR_INVALID_STATE;
        }
        return esp_io_expander_print_state(handles->expander_handle);
    }

句柄结构 ``dev_gpio_expander_handles_t``\ 、配置结构 ``dev_io_expander_config_t`` 和设备初始化函数在 ``esp_board_manager/devices/dev_gpio_expander/dev_gpio_expander.h`` 中声明。
