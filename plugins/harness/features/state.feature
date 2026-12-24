Feature: The state export is deterministic and keeps 90 days of closures
  Statements 17.19 and 17.20, proven over `agentik state export` in a fixture records
  repository.

  Background:
    Given a fixture home
    And a records repository proj
    And its rows are imported

  @adr-17.19
  Scenario: Two exports of one state are byte-equal
    When proj's state is exported twice
    Then the two snapshots are byte-equal and hold the open row
    And the snapshots hold the parked S3 finding n1

  @adr-17.20
  Scenario Outline: A closure within 90 days has a tombstone
    Given proj's row alpha was closed <days> days ago
    When proj's state is exported
    Then the snapshot holds <which> tombstone for alpha

    Examples:
      | days | which |
      | 1    | a     |
      | 89.5 | a     |
      | 90.5 | no    |
