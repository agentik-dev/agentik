Feature: The repository status reads each checkout's posture, cleanliness and leases
  Statements 18.3, 18.4, 18.6 and 18.7, proven over `agentik repo status` in fixture
  checkouts.

  Background:
    Given a fixture home
    And a product checkout proj
    And an unconfigured checkout ext
    And ext is registered as the external target beta of proj

  @adr-18.3
  Scenario Outline: Each checkout is classified
    Given a <given> checkout other
    When `agentik repo status --json --product-repo <proj>` runs in <name>
    Then the verb exits 0
    And the repository reading's posture is "<posture>"

    Examples:
      | given        | name  | posture      |
      | product      | other | product      |
      | managed      | other | managed      |
      | content      | other | content      |
      | unconfigured | ext   | external     |
      | unconfigured | other | unconfigured |

  @adr-18.4
  Scenario: An unknown configuration key is refused at its file and line
    Given a managed checkout other whose config adds the key flavour
    When `agentik repo status --json` runs in other
    Then the verb exits 2
    And the error names the config file at line 3

  @adr-18.6
  Scenario: A clean and a dirty checkout
    Given a managed checkout other
    When `agentik repo status --json` runs in other
    Then the repository reading's clean is true
    When a file is written in other
    And `agentik repo status --json` runs in other
    Then the repository reading's clean is false
    And the repository reading's dirty_count is 1

  @adr-18.6
  Scenario Outline: A changed tracked file makes a checkout dirty
    Given a managed checkout other
    When a tracked file is <how> in other
    And `agentik repo status --json` runs in other
    Then the repository reading's clean is false
    And the repository reading's dirty_count is 1

    Examples:
      | how                 |
      | modified            |
      | modified and staged |

  @adr-18.7
  Scenario: An active lease is reported with its holder
    Given a managed checkout other
    And a lease on other is held by the session proj-session
    When `agentik repo status --json` runs in other
    Then the verb exits 0
    And the reading's leases name the holder proj-session
