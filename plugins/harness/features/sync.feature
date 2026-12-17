Feature: Host sync locks outside the repository and writes only a changed target
  Statements of spec record 12, proven over `agentik-harness sync` in the fixture home.

  Background:
    Given a fixture home
    And a repository to sync

  @adr-12.1
  Scenario: sync takes its lock under the user state folder and makes no lock file in the repository
    When sync runs for the claude driver
    Then sync exits 0
    And a sync lock file is under the state folder
    And no lock file is in the repository

  @adr-12.1
  Scenario Outline: sync takes its state lock exclusively, so it waits while another process holds it <held>
    Given sync has run for the claude driver
    And another process holds each sync lock file under the state folder <held>
    When sync starts for the claude driver
    Then sync asks for the lock and is still waiting two seconds later
    And sync exits 0 once the lock is released

    Examples:
      | held        |
      | exclusively |
      | shared      |

  @adr-12.5
  Scenario Outline: sync over targets whose entries already match writes nothing
    Given sync has run for the <driver> driver
    When sync runs for the <driver> driver
    Then sync exits 0
    And each target reads fresh with its modification time unchanged

    Examples:
      | driver |
      | claude |
      | agy    |

  @adr-12.7
  Scenario: sync replaces the file a symbolic link names atomically, keeping the link and the 0600 mode
    Given the claude settings are a symbolic link to a 0600 file
    When sync runs for the claude driver under an audit hook
    Then sync exits 0
    And the claude settings are still a symbolic link to that file
    And that file was rewritten and its mode is 0600
    And that file was replaced by a new file from a temporary file that is gone
    And the new file was written under a temporary name and renamed onto that file
