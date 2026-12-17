GPIO Expander (``gpio_expander``)
==================================

:link_to_translation:`zh_CN:[中文]`

.. _gpio-expander-intro:

Overview
--------

The ``gpio_expander`` device configures an I2C-connected IO expander. Board code and other devices can use the device handle's ``expander_handle`` member to access the driver APIs for pin direction, level, and pull settings.

This type is suitable for boards where the native GPIO count is insufficient, or where LCD initialization signals, buttons, or power control pins are connected to an IO expander chip.

.. _gpio-expander-usage-modes:

Supported Usage Modes
---------------------

``gpio_expander`` currently supports one usage mode — I2C IO expansion:

- :ref:`gpio-expander-i2c`

.. _gpio-expander-min-config:

Minimal Configuration
---------------------

.. _gpio-expander-i2c:

I2C IO Expansion
^^^^^^^^^^^^^^^^

See complete fields: :ref:`gpio-expander-i2c-full`.

``board_peripherals.yaml`` requires at least one ``i2c`` master peripheral.

``board_devices.yaml``:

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

During initialization, ``gpio_expander`` shifts each 8-bit write address in ``i2c_addr`` right by one bit before probing the I2C bus. It passes the first responding 7-bit address to the chip factory. After the factory creates the driver, BMGR applies the pin directions, initial output levels, and any configured output modes and pull settings. BMGR publishes the matching 8-bit address for other devices on the same I2C bus.

GPIO API Mapping
----------------

Set ``config.gpio_mapping.enabled`` to ``true`` and enable ``CONFIG_IO_EXPANDER_ENABLE_GPIO_API_WRAPPER`` to access the expanded pins through the wrapped ESP-IDF GPIO APIs. Optional ``start_io_num`` selects the first virtual GPIO number and must be at least the target's ``GPIO_NUM_MAX``. When omitted, it defaults to ``GPIO_NUM_MAX``. Pin N maps to ``start_io_num + N``; the registered range covers the driver's ``io_count`` pins, independently of the pins configured as inputs or outputs. Mapped ranges must not overlap.

BMGR registers the mapping after configuring the expander and removes it before deleting the handle. Initialize the expander before using its virtual GPIOs. A device that consumes these GPIOs can declare the expander in ``depends_on``. Ordinary GPIO peripherals initialized by ``esp_board_manager_init()`` are initialized before devices, so they cannot configure these pins before the expander mapping exists.

``gpio_config()`` uses a 64-bit pin mask and can only represent pin numbers below 64. For virtual GPIO numbers 64 and above, use single-pin APIs such as ``gpio_set_direction()`` and ``gpio_set_level()``. Only the GPIO APIs supported by the upstream wrapper are available; interrupts and GPIO matrix routing are not supported.

A mapped pin can be declared as an ordinary ``gpio`` peripheral, for example as an audio codec's ``pa_name``. Set ``init_skip: true`` on that peripheral and declare the expander in the consuming device's ``depends_on``. The consumer then acquires the peripheral after the mapping exists. For pins at or above ``GPIO_NUM_MAX``, GPIO peripheral initialization only creates a handle and skips ``mode``, pull, interrupt, and ``default_level`` configuration. Configure these pins through the expander's input/output masks and level settings or board setup code. Pin numbers 64 and above produce a parser warning and are stored without a GPIO configuration bit mask. The consuming driver must also support the virtual pin number; codec PA bindings require a codec GPIO interface that skips mask-based setup for virtual pins. Generation validates such GPIO peripherals against enabled mapping ranges described by ``start_io_num`` and ``max_pins``; I2C, I2S, and other peripheral signal pins still require native SoC GPIOs. When mapping is enabled, BMGR requires ``max_pins`` to equal the driver's ``io_count`` so the generated and runtime ranges agree.

Audio codec ``pa_name`` and ``reset_name`` bindings store the pin number in ``int16_t`` and accept GPIO numbers from 0 to 32767. Generation rejects larger virtual pin numbers for these bindings.

.. _gpio-expander-full-fields:

All Fields
----------

.. _gpio-expander-i2c-full:

I2C IO Expansion All Fields
^^^^^^^^^^^^^^^^^^^^^^^^^^^^

The PI4IOE5V6408 example includes output modes and pull settings.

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

Component Dependencies
----------------------

Declare the driver component that matches ``chip`` and ``io_expander_factory_entry_t`` in ``dependencies``. The minimal TCA9554 example uses ``espressif/esp_io_expander_tca9554``. The full PI4IOE5V6408 example uses ``espressif/esp_io_expander_pi4ioe5v6408``.

.. _gpio-expander-peripherals:

Required Peripherals
--------------------

.. list-table::
   :header-rows: 1

   * - peripheral type
     - role / format
     - Required
     - Purpose
   * - ``i2c``
     - ``master``
     - Required
     - IO expander chip communication

.. _gpio-expander-code:

Reference Code
--------------

- ``esp_board_manager/test_apps/main/test_dev_gpio_expander.c``: retrieves the ``gpio_expander`` config and handle, and prints the IO expander state.
- ``esp_board_manager/devices/dev_gpio_expander/dev_gpio_expander.c``: I2C address probing, IO direction, and level initialization implementation.

.. _gpio-expander-boards:

Board Reference
---------------

- ``esp_boards/esp32_s3_korvo_2_3/board_devices.yaml``: ``gpio_expander`` configuration.
- ``esp_boards/esp32_s3_korvo_2_3/board_peripherals.yaml``: I2C peripheral configuration.
- ``esp_boards/esp32_s3_korvo_2_3/setup_device.c``: IO expander factory function.
- ``esp_boards/esp32_s3_lcd_ev_board/board_devices.yaml``: ``gpio_expander`` and ``rgb_3wire_spi`` LCD on the same board.
- ``m5stack_boards/m5stack_tab5/board_devices.yaml`` and ``m5stack_boards/m5stack_tab5/setup_device.c``: PI4IOE5V6408 device configurations and factory implementation.
- ``m5stack_boards/m5stack_cores3/board_devices.yaml``: ``gpio_expander`` configuration.

.. _gpio-expander-notes:

Notes
-----

- Set ``output_io_mode_mask``, ``io_pullup_list``, and ``io_pulldown_list`` only if the chip driver supports the corresponding settings.
- Expanded IOs referenced by other devices must be available before those devices are initialized.
- After modifying the IO expander device or I2C peripheral configuration, re-run ``idf.py bmgr -b <board>``.

.. _gpio-expander-factory:

Factory Functions
-----------------

The project must provide ``io_expander_factory_entry_t``. BMGR calls it when creating the IO expander device so the chip component can build an ``esp_io_expander_handle_t``. The component in ``dependencies`` must match ``chip`` and this factory function. The signature is:

.. code-block:: c

   esp_err_t io_expander_factory_entry_t(i2c_master_bus_handle_t i2c_handle,
                                         const uint16_t dev_addr,
                                         esp_io_expander_handle_t *handle_ret)

The board implementation must declare this function as a weak symbol with ``__attribute__((weak))`` and wrap the chip-driver header and function body with ``__has_include``. The board source then still compiles after a downstream ``gen_skip`` of this device or an amend that replaces the factory. See :doc:`/programming-guide/board-directory` for the full convention.

Minimal implementation:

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

Debugging Tips
--------------

.. _gpio-expander-api:

API Reference
-------------

Use :cpp:func:`esp_board_manager_get_device_handle` with a ``void *`` output variable to obtain a pointer to ``dev_gpio_expander_handles_t``. Pass its ``expander_handle`` member of type ``esp_io_expander_handle_t`` to the IO expander driver APIs.

Applications borrow both handles from BMGR. Finish using them before starting deinitialization. If cleanup fails, discard both handles and restart before using the expander again.

After initializing the device named ``gpio_expander``, call ``print_gpio_expander_state()`` to read and log the pin state.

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

The handle structure ``dev_gpio_expander_handles_t``, configuration structure ``dev_io_expander_config_t``, and device initialization functions are declared in ``esp_board_manager/devices/dev_gpio_expander/dev_gpio_expander.h``.
