AI 助手与 MCP
======================================================

:link_to_translation:`en:[English]`

AI 助手可通过模型上下文协议（Model Context Protocol，MCP）查询 ESP Board Manager（BMGR）的配置资料，并按 Skill 提供的任务步骤协助板级适配与迁移。

.. note::

   使用 AI 助手生成或修改板级配置时，须对照原理图人工核对引脚、地址、电平极性和时序等硬件参数。

ESP Pilot MCP
------------------------------------------------------

ESP Pilot MCP 面向 ESP 多媒体应用开发与硬件配置，提供只读的结构化知识目录。AI 助手可直接查询 BMGR 设备与外设类型及开发板签名（开发板名称、SoC 和硬件资源），按章节获取配置文档和 YAML 模板，并按需加载工作流 Skill。

阅读完整的官方文档时，请使用\ `Espressif Documentation MCP <https://mcp.espressif.com/#espressif-documentation>`_\ 。查询第三方组件和驱动时，请使用\ `ESP Component Registry MCP <https://mcp.espressif.com/#esp-component-registry>`_\ 。

接入说明见\ `ESP Pilot MCP 官方接入页 <https://mcp.espressif.com/#esp-pilot-mcp>`_\ 。公开服务地址为\ ``https://mcp.esp-pilot.espressif.com/mcp``\ 。

客户端配置
^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^

Cursor
~~~~~~

将服务条目添加到项目配置文件\ ``.cursor/mcp.json``\ 的\ ``mcpServers``\ 中。

.. code-block:: json

   {
     "mcpServers": {
       "esp-pilot-mcp": {
         "url": "https://mcp.esp-pilot.espressif.com/mcp"
       }
     }
   }

VS Code
~~~~~~~

将服务条目添加到 VS Code 编辑器的工作区配置文件\ ``.vscode/mcp.json``\ 的\ ``servers``\ 中。

.. code-block:: json

   {
     "servers": {
       "esp-pilot-mcp": {
         "type": "http",
         "url": "https://mcp.esp-pilot.espressif.com/mcp"
       }
     }
   }

Claude Code
~~~~~~~~~~~

.. code-block:: bash

   claude mcp add --transport http "esp-pilot-mcp" "https://mcp.esp-pilot.espressif.com/mcp"

Codex
~~~~~

.. code-block:: bash

   codex mcp add esp-pilot-mcp --url "https://mcp.esp-pilot.espressif.com/mcp"

按需 Skill
^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^

.. list-table::
   :header-rows: 1
   :widths: 35 65

   * - Skill
     - 适用场景
   * - ``board-manager-use``
     - 在应用工程中集成 BMGR、选择或切换开发板、生成配置、通过\ ``-a/--amend``\ 局部覆盖配置以及获取运行时句柄。
   * - ``board-manager-create-board``
     - 根据原理图、引脚表、已有的板级支持包（BSP）或板级初始化代码，创建或适配 BMGR 开发板配置。
   * - ``esp-hardware-app-platform-workflow``
     - 涵盖需求确认、硬件分析、BMGR 板级配置，以及 ESP-IDF、ESP-ADF 和 ESP-GMF 多媒体应用开发与验证。

仓库内置 Skill
------------------------------------------------------

仓库在\ ``esp_board_manager/tools/AI_SKILLS/``\ 中提供本地 Skill。

.. list-table::
   :header-rows: 1
   :widths: 25 55 20

   * - Skill
     - 适用场景
     - 入口
   * - ``lcd-touch-i2c-migration``
     - 将旧的\ ``dev_lcd_touch_i2c``\ 与\ ``type: lcd_touch_i2c``\ 迁移到通用\ ``dev_lcd_touch``\ 。新配置使用\ ``type: lcd_touch``\ 和\ ``sub_type: i2c``\ 。迁移涵盖 YAML 字段映射、\ ``setup_device.c``\ 中触摸工厂函数的更新及兼容性检查。
     - ``esp_board_manager/tools/AI_SKILLS/lcd_touch_i2c_migration/SKILL.md``

迁移要求见\ :doc:`/migration/migrate-to-0.6`\ 。

本地使用
^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^

将对应的\ ``SKILL.md``\ 提供给支持 Skill 的 AI 助手，例如 Claude Code 或 Cursor。AI 助手可按 Skill 中的前置条件、判断步骤和检查项协助修改或复查配置。合入前须人工审核修改。
