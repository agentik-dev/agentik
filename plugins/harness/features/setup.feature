Feature: Suite setup registers the root marketplace and records sources
  Statements of spec record 19 over `agentik-harness setup` and `agentik_install`, run in the
  fixture home with a stub claude that registers this repository's top as the marketplace.

  Background:
    Given a fixture home
    And a stub claude that registers this repository's top as the agentik marketplace

  @adr-19.1
  Scenario: setup registers the root manifest, whose 9 plugins are named by relative paths
    When setup runs for the harness from the repository's top
    Then claude was asked once to add the marketplace agentik-dev/agentik
    And the root manifest names the agentik marketplace with 9 plugins, each by a path relative to the top
    And the plugin setup installed is the one the root manifest names for harness

  @adr-19.3
  Scenario: setup records the checkout's coordinates in sources.json alone
    When setup runs for the harness from the repository's top
    Then sources.json under the state folder records the checkout as agentik-harness
    And no other file setup wrote names the checkout, but its journal of commands and the command cache

  @adr-19.11
  Scenario: an entry of ~/.local/bin is replaced by a rename from a temporary file
    Given a launcher ~/.local/bin/agentik-harness placed by install-cli
    When install-cli runs again, audited
    Then the launcher was replaced by one rename from a temporary file beside it, never opened for writing
    And the launcher's inode differs and no temporary file is left in ~/.local/bin
