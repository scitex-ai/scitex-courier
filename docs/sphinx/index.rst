scitex-courier
==============

Deliver a file through relays that must not be able to read it.

.. warning::

   This is a prototype. An AI reviewer attacked it and it was corrected; no outside person has reviewed it.
   Do not protect real secrets with it yet. Read :doc:`limits` first.

.. list-table:: The interfaces
   :header-rows: 1

   * - Interface
     - Where
   * - Python
     - :doc:`api/scitex_courier`
   * - Command line
     - :doc:`cli_reference`
   * - Skills for AI agents
     - ``scitex-courier dev skills list``
   * - MCP
     - none; agents use the command line
   * - HTTP
     - none

.. toctree::
   :maxdepth: 2
   :caption: Start

   installation
   quickstart
   limits

.. toctree::
   :maxdepth: 2
   :caption: Reference

   api/scitex_courier
   cli_reference
