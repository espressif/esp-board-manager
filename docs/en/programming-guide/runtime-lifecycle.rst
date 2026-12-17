Runtime Lifecycle
=================

:link_to_translation:`zh_CN:[中文]`

From a runtime perspective, BMGR enforces a fixed sequence: which peripherals are initialized first, which devices are initialized next, and how to obtain the corresponding handles and configurations.

Initialization Entry Points and Runtime Access
----------------------------------------------

:cpp:func:`esp_board_manager_init` is the full-board initialization entry point. It performs automatic initialization according to the generated board description. Correspondingly, :cpp:func:`esp_board_manager_deinit` releases runtime objects in the opposite direction.

:cpp:func:`esp_board_manager_init_device_by_name` initializes a single device by device name. It is commonly used for ``init_skip``, deferred initialization, or cases where an application opens a device only when a business condition is met.

Applications can use :cpp:func:`esp_board_manager_get_device_config` and :cpp:func:`esp_board_manager_get_periph_config` to obtain effective configuration structures. Without APP or BOARD overrides, these come from the current descriptor. If the descriptor has not been changed by a board revision or C code, this is the C structure generated from YAML. With overrides, they follow the priority described in :doc:`/programming-guide/advanced-runtime`.

Applications can use :cpp:func:`esp_board_manager_get_device_handle` and :cpp:func:`esp_board_manager_get_periph_handle` to obtain runtime handles. These APIs only return handles for initialized objects; they do not initialize devices or peripherals.

Key Behaviors
-------------

- **Peripherals initialize first, devices initialize second**: When :cpp:func:`esp_board_manager_init` is called, BMGR always executes in peripheral-first, device-second order.
- **Overall traversal order follows YAML declaration order**: :cpp:func:`esp_board_device_init_all` traverses devices in the order they appear in ``board_devices.yaml``.
- ``depends_on`` **declares initialization dependencies between devices**: When a device is configured with ``depends_on``, :cpp:func:`esp_board_device_init` recursively initializes the listed dependencies before initializing that device, regardless of declaration order in YAML. There is no need to manually order those devices in ``board_devices.yaml``. If a dependency has already been initialized through another path (``ref_count > 0``), it is not re-created. A device may declare multiple dependencies of any type.
- **Deinitialization converges by reference count**: Both devices and peripherals maintain an internal reference count (``ref_count``). Reinitializing the same object does not create a new instance; it increments the reference count. The resource is only actually released when the count drops to zero.
- ``init_skip`` **skips automatic initialization**: For a device or peripheral with ``init_skip: true``, :cpp:func:`esp_board_manager_init` does not automatically create its runtime handle. Initialize a skipped device with :cpp:func:`esp_board_manager_init_device_by_name`. Initialize a skipped peripheral with :cpp:func:`esp_board_periph_init`, or by initializing a device that references it. Then obtain the handle with :cpp:func:`esp_board_manager_get_device_handle` or :cpp:func:`esp_board_manager_get_periph_handle`.
- ``power_ctrl_device`` **selects the power controller**. BMGR requests power before driver initialization. If automatic power-on fails and the controller rolls back cleanly, BMGR logs a warning and still tries to initialize the driver. A controller with incomplete cleanup blocks initialization. If the driver starts, later init calls retry power-on.
- Each device instance holds its own reference to a shared power controller. If ``depends_on`` and ``power_ctrl_device`` name the same controller, the device holds one reference. When the last user releases the controller, BMGR calls its cleanup function. The controller implementation determines whether cleanup switches off the supply.

BMGR's runtime model does not compress all initialization logic into a single ``init()`` call; instead, it organizes the initialization order according to the board description, while preserving runtime behaviors such as reference counting, deferred initialization, inter-device dependencies, and power control.

.. _bmgr-init-failure:

Initialization and Cleanup Failures
-----------------------------------

The initializer is responsible for releasing resources created by a failed initialization attempt and reporting the result through its return value and output handle.

While prepare remains usable, each device or peripheral follows these rules:

.. list-table:: Initialization and cleanup failures
   :header-rows: 1
   :widths: 35 40 25

   * - Scenario
     - BMGR behavior
     - Application action
   * - Init fails, resources are released, and the initializer returns a NULL handle
     - Clear the resource's ownership record
     - Fix the cause and retry init
   * - A device still depends on the device being released
     - Reject the request before calling the driver. Keep the handle and reference count unchanged.
     - Release the dependent device first
   * - Init fails with a non-NULL output handle, or dependency rollback fails
     - Keep the configuration and any outstanding dependencies. No usable handle is published.
     - Restart before using the affected resource again
   * - The last reference is released and the driver or a dependency fails during cleanup
     - Return the error. The reference count stays at zero and the old handle is invalid.
     - Discard borrowed handles. Restart before using the affected resource again.

For example, a display driver may delete a panel successfully and then fail to release its I2C bus. Stop using the panel before the final deinit call. The error does not establish that the panel still exists.

After incomplete cleanup, BMGR logs ``restart required``. Further init and deinit calls for the affected resource return ``ESP_ERR_INVALID_STATE``. Handle lookups fail and clear the output pointer. Configuration and driver overrides stay locked. Bulk cleanup reports an error without invoking the failed callback again. BMGR skips bulk peripheral cleanup because a failed device may still own a bus. Independent resources can still be released by name. The application decides when to restart.

These restrictions apply to the affected resources. Other independent devices remain usable unless prepare itself fails as described in :ref:`bmgr-prepare-failure`. An initializer must report incomplete rollback by returning an error and a non-NULL handle. BMGR cannot detect failures hidden by the driver.

The bulk entry points :cpp:func:`esp_board_device_init_all` and :cpp:func:`esp_board_periph_init_all` complete prepare before traversing descriptors, including when every descriptor has ``init_skip: true``. A prepare error is returned immediately. After prepare succeeds, individual driver errors are logged and initialization continues with the remaining resources.

Board Pre-init Hook
-------------------

:cpp:func:`esp_board_runtime_pre_init` is a fixed weak symbol. The library provides a default that returns ``ESP_OK``. A final application may supply exactly one strong definition; multiple strong definitions fail at link time. There is no ``board_info.yaml`` field and no generated function-pointer registry. Place the strong definition in board sources such as ``setup_device.c``.

The hook runs on the first prepare attempt. After prepare succeeds, later calls do not run the hook again. :cpp:func:`esp_board_manager_init`, :cpp:func:`esp_board_periph_init`, :cpp:func:`esp_board_device_init`, and :cpp:func:`esp_board_periph_init_custom` all call prepare before creating a handle, so the hook cannot be skipped. :cpp:func:`esp_board_manager_prepare` is an optional, idempotent public entry if the application must read board-overridden effective config before any init.

Prepare and init must run from a FreeRTOS task (a valid current-task handle is required). The hook may edit writable descriptor/handle tables and call ``override_config`` / ``set_ops``; override calls write the BOARD layer. The prepare owner may initialize a resource and query its handle inside the hook. Recursive prepare in the same task does not run the hook again; other tasks cannot query intermediate state. The hook must deinitialize hardware it created before returning an error; restoring config tables does not clean up hardware. Failure handling is described below.

Use ``idf.py bmgr -b <board> --writable`` to generate writable descriptor tables. When adding C-defined nodes, raise ``ESP_BOARD_MANAGER_DEVICE_TABLE_MAX_NUM`` or ``ESP_BOARD_MANAGER_PERIPH_TABLE_MAX_NUM`` in project configuration to include the extra nodes. The default limit equals the number of generated nodes. A new device needs descriptor and handle nodes with the same name and type. A new peripheral needs a descriptor plus matching shared ``type + role`` ops or a per-name ``esp_board_periph_set_ops`` call. Nodes and config storage must remain valid for the runtime lifetime.

``manager deinit`` does not clear BOARD or APP overrides and does not move prepare back to ``UNPREPARED``. Override layer semantics, restore rules, and ``ref_count`` gating are documented in :doc:`/programming-guide/advanced-runtime`.

Runtime constraints and configuration considerations:

- A board pre-init hook may initialize resources and query their handles. It must deinitialize resources it created before returning an error.
- When configuring multiple logical peripherals, verify their physical bus relationship. BMGR does not automatically share one physical bus merely because two peripherals use the same ``port`` value.

.. _bmgr-prepare-failure:

Prepare Failures
----------------

Prepare runs the board hook and validates the modified resource tables. If either step fails, BMGR checks whether any resource ownership records remain:

.. list-table:: Scope of a prepare failure
   :header-rows: 1
   :widths: 35 40 25

   * - State at failure
     - BMGR behavior
     - Application action
   * - No resources remain held
     - Immediately restore the old tables, clear BOARD overrides installed by the hook, and return to ``UNPREPARED``
     - Retry prepare, which runs the hook again
   * - Resources remain unreleased
     - Keep the current tables, handles, and required config; free the old table backups and enter ``FAILED``
     - Normal BMGR runtime operations are unavailable globally; restart before using them again

In ``FAILED``, later prepare, init, deinit, config updates, and revision apply calls are rejected. Runtime resource queries are also rejected. These restrictions apply to every resource, including resources that initialized successfully and resources not yet initialized, and remain in effect until the system restarts.

For example, the hook may initialize a camera successfully before another check fails. If the hook does not release the camera before returning an error, prepare enters ``FAILED``. The camera's own initialization does not have to fail.

The current tables and config remain allocated so memory still used by drivers stays valid. Retaining these records does not make the resources usable through BMGR. Keep C-defined nodes and referenced data valid until restart.

The log message is:

.. code-block:: text

   Board prepare failed with unreleased resources; restart required

BMGR does not restart automatically. The application decides whether to restart after the failure; later calls to the affected runtime APIs normally return ``ESP_ERR_INVALID_STATE``.

Legacy APIs
-----------

Only the following remain as legacy / deprecated ABI:

- :cpp:func:`esp_board_periph_init_custom` — updates the shared ``(type, role)`` handler and initializes immediately; it is not the per-name variant path. Prefer the board pre-init hook or APP :cpp:func:`esp_board_periph_set_ops`.
- :cpp:func:`esp_board_manager_register_device_handle` — splices a caller-owned handle into the generated list and bypasses descriptor and APP/BOARD layers. For an existing device name, use :cpp:func:`esp_board_device_set_ops`; do not inject unknown devices through this function.

Other APIs retain their existing status and are not considered legacy or deprecated APIs.
