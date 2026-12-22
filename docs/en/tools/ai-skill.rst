AI Assistant and MCP
====================

:link_to_translation:`zh_CN:[中文]`

AI assistants can query ESP Board Manager (BMGR) configuration information through the Model Context Protocol (MCP) and use Skills to follow board adaptation and migration procedures.

.. note::

   When an AI assistant generates or modifies a board configuration, manually verify hardware parameters such as pin assignments, addresses, signal polarity, and timing against the schematic.

ESP Pilot MCP
-------------

ESP Pilot MCP is a read-only structured catalog for ESP multimedia application development and hardware configuration. AI assistants can look up BMGR device and peripheral types and board signatures (board names, SoCs, and hardware resources), retrieve configuration documentation and YAML templates by section, and load workflow Skills on demand.

Use `Espressif Documentation MCP <https://mcp.espressif.com/#espressif-documentation>`_ to read the full official documentation. Use `ESP Component Registry MCP <https://mcp.espressif.com/#esp-component-registry>`_ to look up third-party components and drivers.

See the `official ESP Pilot MCP setup page <https://mcp.espressif.com/#esp-pilot-mcp>`_ for connection instructions. The public service URL is ``https://mcp.esp-pilot.espressif.com/mcp``.

Client Configuration
^^^^^^^^^^^^^^^^^^^^

Cursor
~~~~~~

Add the server entry to ``mcpServers`` in the project's ``.cursor/mcp.json`` file.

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

Add the server entry to ``servers`` in the VS Code editor's workspace configuration file, ``.vscode/mcp.json``.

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

On-Demand Skills
^^^^^^^^^^^^^^^^

.. list-table::
   :header-rows: 1
   :widths: 35 65

   * - Skill
     - Use Case
   * - ``board-manager-use``
     - Integrate BMGR into an application project, select or switch boards, generate configuration, override parts of the configuration with ``-a/--amend``, and obtain runtime handles.
   * - ``board-manager-create-board``
     - Create or adapt BMGR board configurations from schematics, pin tables, existing board support packages (BSPs), or board initialization code.
   * - ``esp-hardware-app-platform-workflow``
     - Covers requirements confirmation, hardware analysis, BMGR board configuration, and multimedia application development and validation with ESP-IDF, ESP-ADF, and ESP-GMF.

Repository Built-in Skills
--------------------------

The repository provides local Skills under ``esp_board_manager/tools/AI_SKILLS/``.

.. list-table::
   :header-rows: 1
   :widths: 25 55 20

   * - Skill
     - Applicable Scenario
     - Entry Point
   * - ``lcd-touch-i2c-migration``
     - Migrate the legacy ``dev_lcd_touch_i2c`` and ``type: lcd_touch_i2c`` to the generic ``dev_lcd_touch``. The new configuration uses ``type: lcd_touch`` and ``sub_type: i2c``. The migration covers YAML field mapping, updates to the touch factory function in ``setup_device.c``, and compatibility checks.
     - ``esp_board_manager/tools/AI_SKILLS/lcd_touch_i2c_migration/SKILL.md``

For migration requirements, see :doc:`/migration/migrate-to-0.6`.

Local Use
^^^^^^^^^

Provide the corresponding ``SKILL.md`` file to an AI assistant that supports Skills, such as Claude Code or Cursor. The assistant can follow the Skill's prerequisites, decision steps, and checks to help modify or review the configuration. Review the changes manually before merging.
