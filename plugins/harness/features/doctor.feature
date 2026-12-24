Feature: The suite doctor's groups and a healthy install
  Statements of spec record 20 over `agentik-harness doctor`, run in the fixture home after
  setup has installed the harness; every other plugin is a fixture plugin whose command answers
  `describe` and `doctor` as a healthy plugin does.

  Background:
    Given a fixture home
    And a stub claude that registers this repository's top as the agentik marketplace
    And setup runs for the harness from the repository's top

  @adr-27.1
  Scenario: doctor shows one group for each installed plugin of the root marketplace
    Given the root marketplace's other plugins installed as fixture plugins
    When doctor runs with ~/.local/bin first on PATH
    Then doctor shows one group for each plugin of the root manifest, 9

  @adr-27.1
  Scenario: a plugin that ships no command still has its group
    Given the root marketplace's other plugins installed as fixture plugins, observer with no command
    When doctor runs with ~/.local/bin first on PATH
    Then doctor shows one group for each plugin of the root manifest, 9

  @adr-20.8
  Scenario: a healthy default install exits 0 with no fail and no unknown row
    Given the default set's other plugins installed as fixture plugins
    When doctor runs with ~/.local/bin first on PATH
    Then doctor exits 0 with no fail and no unknown row
