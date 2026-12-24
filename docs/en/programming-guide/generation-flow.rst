Code Generation and Build Integration
======================================

:link_to_translation:`zh_CN:[中文]`

Before compilation, BMGR parses the board's YAML description into a set of explicit configuration source files and build inputs. ``idf.py bmgr`` is the user-facing entry command.

When running ``idf.py bmgr -b <board>``, BMGR performs the following steps in order:

1. Scans board directories, collecting candidate boards from the default directory, custom directory, and component directories.
2. Determines the currently selected board based on the command-line arguments (name or index). ``-c "path_a;path_b"`` scans each root in order; a bare ``-b board_name`` selects the last scanned match. ``-l`` lists every same-named board and groups customer boards by ``<root-basename>`` or ``<root-basename>/<relative-parent>``; when several ``-c`` roots share a source label, the list header appends the root path relative to the project (that suffix is not a filter token). Use ``-b INDEX``, ``-b source/board_name``, or ``-b /path/to/board`` to pick a specific record; BMGR errors instead of guessing when a qualified name still matches more than one board.
3. Locates the board's ``board_peripherals.yaml``, ``board_devices.yaml``, ``board_info.yaml``, ``sdkconfig.defaults.board``, and ``Kconfig.projbuild``.
4. Parses peripherals and devices, generating corresponding configuration structures, handle tables, and board-level metadata.
5. Validates the selected board configuration, including SoC capabilities, hardware limits, I/O validity, and I/O conflicts.
6. Generates the ``Kconfig.projbuild`` for the current board and appends the board directory's ``Kconfig.projbuild``.
7. Generates ``board_manager.defaults``, connecting the board's default configuration and capability symbols to the build.
8. Outputs the source files, build files, and tooling summary files under ``components/gen_bmgr_codes`` for compilation.

In BMGR's model, board configuration code comes from the YAML file description and the script's parsing and generation process, not from manually selecting devices or peripherals in ``menuconfig``. ``components/gen_bmgr_codes`` is not a cache or a view-only intermediate artifact; it is an actual component that participates in the ESP-IDF build.

Generated Output Files
-----------------------

.. list-table::
   :header-rows: 1
   :widths: 30 70

   * - File
     - Description
   * - ``gen_board_periph_config.c``
     - Peripheral configuration structure definitions generated from ``board_peripherals.yaml``.
   * - ``gen_board_periph_handles.c``
     - Generated peripheral handle entry points, type mappings, and initialization function hooks.
   * - ``gen_board_device_config.c``
     - Device configuration structure definitions generated from ``board_devices.yaml``.
   * - ``gen_board_device_handles.c``
     - Generated device handle entry points, initialization/deinitialization function mappings, and device linked list.
   * - ``gen_board_info.c``
     - Generated board-level metadata, such as board name, chip, version, description, and manufacturer.
   * - ``gen_board_device_custom.h``
     - Configuration struct definitions for ``type: custom`` devices, used by application-side ``init`` and ``deinit``.
   * - ``gen_board_device_defines.h``
     - Optional C/C++ macros for device presence and selected device parameters.
   * - ``board_manager.defaults``
     - ``sdkconfig`` default entries for the current board, along with the corresponding device and peripheral capability symbols.
   * - ``Kconfig.projbuild``
     - Kconfig symbol definitions and selection entries for the current board, projecting board-level capabilities into the project configuration system.
   * - ``idf_component.yml``
     - Component dependency manifest for the current board; device ``dependencies`` are reflected here.
   * - ``gen_board_metadata.yaml``
     - A unified board-level summary for tooling and debugging; useful for viewing the devices, peripherals, component dependencies, and occupied I/O of the current board.

Use ``idf.py bmgr -b <board> --gen-defines`` to generate the macro header. The option is off by default, and regenerating without it removes the previous header. With ``board_revisions``, BMGR emits presence macros only for devices present in the base board and every revision. It emits parameter macros only when the type and value are identical across those configurations.

The macros are snapshots of the resolved YAML at generation time. They remain fixed after calls to ``esp_board_device_override_config()``, runtime table edits, and additions of runtime nodes.

BMGR generates ``board_manager.defaults`` from the board-level YAML. When ``idf.py`` creates ``sdkconfig``, ESP-IDF reads these defaults to configure which board devices and peripherals to compile.

During debugging, it is recommended to triage by symptom:

- If the behavior does not match expectations, check ``gen_board_periph_config.c`` and ``gen_board_device_config.c`` first.
- If the symptom is a build failure or dependency resolution error, check whether the generated files under ``components/gen_bmgr_codes`` are complete, whether the capability symbols in ``board_manager.defaults`` match expectations, and whether ``sdkconfig`` is consistent with ``board_manager.defaults``.

Assembling and Overriding board_manager.defaults and Kconfig.projbuild
----------------------------------------------------------------------

``board_manager.defaults`` is the board-level defaults file through which BMGR connects board configuration to ESP-IDF build configuration. Based on the current board YAML, BMGR generates capability symbols such as ``CONFIG_ESP_BOARD_PERIPH_*_SUPPORT``, ``CONFIG_ESP_BOARD_DEV_*_SUPPORT``, and ``CONFIG_ESP_BOARD_DEV_<DEV>_SUB_<SUB>_SUPPORT``. These symbols participate in the subsequent build and control whether device, peripheral, and device sub-type code is compiled. Users should not manually write these BMGR-managed capability symbols in the project ``sdkconfig.defaults``; board-level differences should be managed through ``sdkconfig.defaults.board`` or amend.

When running ``idf.py bmgr -b <board> [-a <amend>]``, BMGR assembles the final ``board_manager.defaults`` and ``Kconfig.projbuild`` in the following order, with **later entries overriding earlier ones**:

1. BMGR auto-generated section: ``CONFIG_IDF_TARGET``, ``CONFIG_ESP_BOARD_<BOARD>=y``, ``CONFIG_ESP_BOARD_NAME``, and the capability symbols derived from YAML parsing: ``CONFIG_ESP_BOARD_PERIPH_*_SUPPORT``, ``CONFIG_ESP_BOARD_DEV_*_SUPPORT``, and ``CONFIG_ESP_BOARD_DEV_<DEV>_SUB_<SUB>_SUPPORT``.
2. The ``sdkconfig.defaults.board`` and ``Kconfig.projbuild`` in the board directory (if present).
3. The ``sdkconfig.defaults.board`` and ``Kconfig.projbuild`` fragments listed under ``apply:`` in the ``board_amend.yaml`` manifest, appended **strictly in the order they appear in** ``apply:``. To have one fragment override another amend fragment, place it later in the ``apply:`` list.

When duplicate ``CONFIG_*`` entries appear in ``board_manager.defaults``, BMGR keeps the last occurrence and rewrites earlier duplicate lines as comments in the form ``# BMGR_CONFIG_OVERRIDE by <section>: <original line>``, making override relationships easy to trace. ``Kconfig.projbuild`` is assembled by plain-text concatenation; a ``# --- <label>: <path> ---`` marker is inserted before each segment to indicate its source.

.. note::

   The ``sdkconfig.defaults.board`` and ``Kconfig.projbuild`` files listed in the ``board_amend.yaml`` manifest must be explicitly listed under ``apply:`` to be included in the merge. Files placed in the amend directory but not listed are ignored and an INFO log is emitted. See :doc:`/create-board/amend` for details.

.. _sdkconfig-defaults-precedence:

Build Integration: SDKCONFIG_DEFAULTS Precedence
-------------------------------------------------

During the build, ESP-IDF reads a set of ``SDKCONFIG_DEFAULTS``. The files are declared by the ``SDKCONFIG_DEFAULTS`` environment variable or CMake variable, and separated by ``;``.

To ensure the selected board's defaults take effect while still allowing project, environment, and command-line overrides, when the project has no ``sdkconfig``, BMGR assembles ``SDKCONFIG_DEFAULTS`` for ``idf.py build``, ``idf.py menuconfig``, and ``idf.py reconfigure`` in the following default order (later entries take precedence):

1. Project ``sdkconfig.defaults`` (lowest)
2. ``components/gen_bmgr_codes/board_manager.defaults`` (board-level defaults, including amend)
3. Project-root ``board_manager.defaults.<board_name>`` (if present)
4. Environment ``SDKCONFIG_DEFAULTS``
5. Explicit ``-D SDKCONFIG_DEFAULTS`` (highest)

``board_manager.defaults.<board_name>`` sets project-level Kconfig defaults for a single board. See :ref:`project-board-sdkconfig-defaults` for details and usage examples.

When passing custom defaults through ``-D SDKCONFIG_DEFAULTS`` (or the environment variable), list all required files in the desired order, or pass only the extra override files:

- If ``board_manager.defaults`` and ``board_manager.defaults.<board_name>`` are omitted, or only ``sdkconfig.defaults`` appears at the front in the default order (for example, ``-D SDKCONFIG_DEFAULTS="sdkconfig.defaults;sdkconfig.ci"``), BMGR inserts the board defaults in the default order above so ``sdkconfig.defaults`` does not override board settings.
- If you specify another order in ``-D SDKCONFIG_DEFAULTS`` (for example, placing ``board_manager.defaults`` before ``sdkconfig.defaults``, or listing ``board_manager.defaults.<board_name>`` explicitly), BMGR preserves the order in ``-D`` without reordering it.

With an existing ``sdkconfig``, regular builds only warn about inconsistencies without modifying ``sdkconfig``. Reselecting the same board with ``idf.py bmgr -b <board>`` updates the board selection and device/peripheral capability symbols using the precedence above (reusing the explicit defaults cached in the current build directory when ``-D SDKCONFIG_DEFAULTS`` is omitted) while preserving other settings.

When switching boards, ``idf.py bmgr -b <other_board>`` regenerates ``board_manager.defaults`` and ``Kconfig.projbuild``, and backs up and cleans up the capability macros written by the previous board from the old ``sdkconfig``.

.. note::

   In addition to explicit ``-a/--amend``, BMGR supports **auto-amend**: under the same scan paths used for boards (including ``-c`` paths), it automatically finds a directory whose name equals the currently selected board, that contains a ``board_amend.yaml``, and that is not itself a full board directory (convention ``<scan_root>/<board_name>/board_amend.yaml``), and applies it as that board's amend. ``-c/--customer-path`` now accepts multiple semicolon-separated paths (for example ``-c "overlays_a;overlays_b"``), where later paths take precedence. By placing each board's overlay under one root and passing a single ``-c``, every board can share the exact same command. Explicit ``-a/--amend`` has the highest precedence and overrides all auto-amend; set ``ESP_BOARD_MANAGER_DISABLE_AUTO_AMEND=1`` to disable auto-discovery. See :doc:`/create-board/amend` for details.
