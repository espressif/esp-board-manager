运行时生命周期
==========================================================================

:link_to_translation:`en:[English]`

从运行时角度看，BMGR 固定了一组顺序：先初始化哪些外设、再初始化哪些设备、如何获取对应的句柄与配置。

初始化入口与运行时访问
----------------------------

:cpp:func:`esp_board_manager_init` 是整板初始化入口，用于按生成的板级描述完成自动初始化。对应地，:cpp:func:`esp_board_manager_deinit` 按相反方向释放运行时对象。

:cpp:func:`esp_board_manager_init_device_by_name` 用于按 device 名称初始化单个设备，常用于 ``init_skip``、延迟初始化或按业务条件打开某个设备的场景。

应用可通过 :cpp:func:`esp_board_manager_get_device_config` 和 :cpp:func:`esp_board_manager_get_periph_config` 获取有效配置结构体。没有 APP 或 BOARD 覆盖时，配置来自当前 descriptor；如果 descriptor 未被 board revision 或 C 代码修改，该值就是 YAML 解析生成的 C 结构。存在覆盖时，优先级见 :doc:`/programming-guide/advanced-runtime`。

应用可通过 :cpp:func:`esp_board_manager_get_device_handle` 和 :cpp:func:`esp_board_manager_get_periph_handle` 获取运行时句柄。这两个 API 只返回已初始化对象的句柄，不会主动初始化设备或外设。

关键行为
--------------

- **外设先初始化，设备后初始化**：调用 :cpp:func:`esp_board_manager_init` 时，BMGR 固定按先外设、后设备的顺序执行。
- **整体遍历顺序与 YAML 书写顺序相关**：:cpp:func:`esp_board_device_init_all` 按 ``board_devices.yaml`` 中的条目顺序遍历设备。
- ``depends_on``\ **声明设备间的初始化依赖**：当 device 配置了 ``depends_on`` 时，:cpp:func:`esp_board_device_init` 在初始化该 device 之前会递归先初始化所列依赖设备，与 YAML 中条目的前后顺序无关，无需在 ``board_devices.yaml`` 中手动保证顺序。依赖设备若已由其他路径初始化（``ref_count > 0``），不会重复创建实例。依赖的设备类型不限，一个设备可以声明多个依赖项。
- **反初始化按引用计数收敛**：设备和外设内部均维护引用计数（``ref_count``）。重复初始化同一对象时，不会重复创建实例，而是增加引用计数。计数降至 0 时才真正释放。
- ``init_skip``\ **跳过自动初始化**：对于 ``init_skip: true`` 的 device 或 peripheral，:cpp:func:`esp_board_manager_init` 不会自动创建运行时句柄。跳过的设备需通过 :cpp:func:`esp_board_manager_init_device_by_name` 初始化；跳过的外设需调用 :cpp:func:`esp_board_periph_init`，或初始化引用它的设备。之后再调用 :cpp:func:`esp_board_manager_get_device_handle` 或 :cpp:func:`esp_board_manager_get_periph_handle` 获取句柄。
- ``power_ctrl_device``\ **指定供电设备**。BMGR 在初始化设备驱动前请求上电。若自动上电失败且控制器已完成回滚，BMGR 会记录警告并继续尝试初始化驱动。若控制器清理失败，BMGR 会拒绝初始化该设备。驱动启动成功后，再次初始化同一设备时会重试上电。
- 多个设备共享同一个电源控制器时，每个设备实例独立持有引用。同一设备的 ``depends_on`` 和 ``power_ctrl_device`` 指向同一控制器时，只持有一份引用。最后一个用户释放控制器时，BMGR 调用控制器的清理函数。实际是否断电取决于该控制器的实现。

BMGR 的运行时模型不会将所有初始化逻辑压缩到一次 ``init()`` 调用中，而是按板级描述组织初始化顺序，同时保留引用计数、延迟初始化、设备间依赖和电源控制等运行时行为。

.. _bmgr-init-failure:

初始化与清理失败
----------------------

初始化函数负责清理本次初始化失败前已经创建的资源，并通过返回值和输出句柄报告结果。

prepare 正常可用时，单个设备或外设按以下规则处理：

.. list-table:: 初始化和清理失败的处理
   :header-rows: 1
   :widths: 35 40 25

   * - 场景
     - BMGR 的处理
     - 应用后续操作
   * - init 失败，资源已清理，初始化函数返回空句柄
     - 清除该资源的占用记录
     - 解决失败原因后可重试 init
   * - 其他设备仍在使用待释放的设备
     - 在调用驱动前拒绝释放，保留原句柄和引用计数
     - 先释放依赖该设备的使用者
   * - init 失败并返回非空句柄，或回滚依赖时清理失败
     - 保留配置和尚未释放的依赖，不提供可用句柄
     - 重启后才能再次使用受影响的资源
   * - 最后一次 deinit 已开始，驱动或依赖清理失败
     - 返回清理错误，引用计数保持为零，旧句柄失效
     - 丢弃借用的句柄，重启后才能再次使用受影响的资源

例如，屏幕驱动可能已经删除面板，随后释放 I2C 总线时才报错。应用应在最后一次 deinit 前停止使用面板，不能根据错误返回值判断原面板仍然可用。

清理不完整时，BMGR 会打印 ``restart required``。对该资源再次调用 init 或 deinit 均返回 ``ESP_ERR_INVALID_STATE``。查询句柄会失败并将输出指针置空，配置和驱动回调也不能再替换或恢复。批量释放会返回错误，不再调用失败的清理回调。由于失败的设备可能仍占用总线，BMGR 会跳过外设批量释放。仍可按名称单独释放无关资源。应用自行决定何时重启。

上述限制只针对受影响的资源。其他独立设备仍可用。若 prepare 本身失败，则适用 :ref:`bmgr-prepare-failure` 中的全局限制。初始化函数回滚不完整时，必须返回错误和非空句柄。BMGR 无法检测驱动未上报的清理错误。

批量入口 :cpp:func:`esp_board_device_init_all` 与 :cpp:func:`esp_board_periph_init_all` 会先完成 prepare，再遍历 descriptor；所有条目均为 ``init_skip: true`` 时也会执行 prepare。prepare 失败时立即返回错误。prepare 成功后，单个驱动的初始化错误会记录到日志，并继续初始化其余资源。

板级 Pre-init Hook
------------------

:cpp:func:`esp_board_runtime_pre_init` 是固定的 weak 符号。库提供默认实现并返回 ``ESP_OK``。最终应用可提供且仅可提供一个同名强实现；多个强定义会在链接阶段失败。不在 ``board_info.yaml`` 增加字段，也不生成函数指针注册表。强实现通常放在 ``setup_device.c`` 等板级源文件中。

Hook 在首次 prepare 时执行。prepare 成功后，后续调用不再重复执行 hook。:cpp:func:`esp_board_manager_init`、:cpp:func:`esp_board_periph_init`、:cpp:func:`esp_board_device_init` 与 :cpp:func:`esp_board_periph_init_custom` 都会在创建 handle 前调用 prepare，因此无法绕过 hook。若应用需要在任何 init 之前读取已应用 BOARD 覆盖后的有效配置，可显式调用幂等的公开接口 :cpp:func:`esp_board_manager_prepare`。

prepare 与 init 必须在 FreeRTOS 任务中运行（需要有效的当前任务句柄）。Hook 可以修改可写的 descriptor/handle 表，并调用 ``override_config`` / ``set_ops``；覆盖 API 在 hook 中写入 BOARD 层。prepare owner 在 hook 中也可以初始化资源并查询其 handle。同一任务递归进入 prepare 时不会再次运行 hook；其他任务在 prepare 期间不能查询中间状态。Hook 必须在返回失败前反初始化自己创建的硬件资源；恢复配置表不会代替硬件清理。prepare 失败的处理见下文。

使用 ``idf.py bmgr -b <board> --writable`` 生成可写 descriptor 表。若 hook 要新增 C 节点，在项目配置中将 ``ESP_BOARD_MANAGER_DEVICE_TABLE_MAX_NUM`` 或 ``ESP_BOARD_MANAGER_PERIPH_TABLE_MAX_NUM`` 调高到足以容纳新增节点；默认上限等于生成的节点数。新增 device 需同时挂接同名、同 ``type`` 的 descriptor 与 handle 节点；新增 peripheral 需挂接 descriptor，并提供匹配的公共 ``type + role`` ops 或调用 ``esp_board_periph_set_ops``。节点与配置内存必须在运行期间保持有效。

``manager deinit`` 不会清除 BOARD 或 APP 覆盖，也不会把 prepare 打回 ``UNPREPARED``。覆盖分层、restore 规则与 ``ref_count`` 门禁见 :doc:`/programming-guide/advanced-runtime`。

运行时限制与配置注意事项：

- 板级 pre-init hook 可以初始化资源并查询 handle。返回失败前须反初始化自己创建的资源，避免活动资源及其配置跨越失败的 prepare。
- 配置多个逻辑 peripheral 时，请确认其物理总线关系。BMGR 不会因为两个 peripheral 使用相同的 ``port`` 值就自动共享同一条物理总线。

.. _bmgr-prepare-failure:

prepare 失败处理
----------------------

prepare 包括执行板级 hook 和检查修改后的资源表。任一步失败时，BMGR 根据是否仍有资源占用记录决定后续行为：

.. list-table:: prepare 失败的影响范围
   :header-rows: 1
   :widths: 35 40 25

   * - 失败时的情况
     - BMGR 的处理
     - 应用后续操作
   * - 没有资源仍被占用
     - 当场恢复旧表、清除本次 hook 设置的 BOARD 覆盖，回到 ``UNPREPARED``
     - 可以重试 prepare，重新执行 hook
   * - 仍有资源未释放
     - 保留当前表、句柄和所需配置，释放旧表备份，进入 ``FAILED``
     - BMGR 的正常运行时操作整体不可用，需重启后再使用

进入 ``FAILED`` 后，后续 prepare、init、deinit、配置修改和 revision apply 会被拒绝，运行时资源查询也会被拒绝。限制适用于所有资源，包括之前已初始化成功的资源和尚未初始化的资源，并持续到系统重启。

例如，hook 成功初始化了 camera，随后另一项检查失败。如果 hook 没有在返回失败前释放 camera，prepare 失败时就会进入 ``FAILED``。这不要求 camera 自身初始化失败。

保留当前表和配置，是为了让仍被驱动使用的内存保持有效。保留记录不代表这些资源还可以继续通过 BMGR 使用。C 定义的节点和引用数据必须保持有效，直到重启。

此时日志为：

.. code-block:: text

   Board prepare failed with unreleased resources; restart required

BMGR 不会自动重启。应用收到失败后自行决定是否重启；后续继续调用相关运行时接口通常会得到 ``ESP_ERR_INVALID_STATE``。

遗留 API
--------

仅以下接口作为遗留 / 弃用 ABI 保留：

- :cpp:func:`esp_board_periph_init_custom` — 更新共享的 ``(type, role)`` handler 并立即初始化，并非按名称的 variant 机制。新代码应使用板级 pre-init hook 或 APP 侧的 :cpp:func:`esp_board_periph_set_ops`。
- :cpp:func:`esp_board_manager_register_device_handle` — 将调用者拥有的 handle 节点插入生成列表，并绕过 descriptor 与 APP/BOARD 层。已有设备名称请使用 :cpp:func:`esp_board_device_set_ops`；不要通过该接口注入未知设备。

除上述接口外，其他 API 仍按现有状态使用，不视为遗留或弃用 API。
