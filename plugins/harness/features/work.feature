Feature: The work verbs read the records and the live worktrees
  Statements 17.4, 17.7 and 17.8, proven over `agentik work` in a fixture records repository.

  Background:
    Given a fixture home
    And a records repository proj

  @adr-17.4
  Scenario Outline: An edit to a record path refuses the import
    Given proj's row file has an <how> edit
    When `agentik work import-rows --json` runs in proj
    Then the verb exits 2
    And the store holds no work item

    Examples:
      | how      |
      | staged   |
      | unstaged |

  @adr-17.7
  Scenario: Each listed item holds the 22 keys
    Given its rows are imported
    When `agentik work list --json` runs in proj
    Then the verb exits 0
    And each listed item holds these keys first, in this order
      """
      row repo level from depends_on waits state stale branch worktree tip dirty past record
      head gate ruling owed next cut asks statements
      """

  @adr-17.8
  Scenario: The dirty count is read when the list runs
    Given its rows are imported
    And proj has a worktree for its row alpha
    When `agentik work list --json --repo-dir <proj>` runs in proj
    Then the listed row alpha reads dirty 0
    When a file is written in that worktree
    And `agentik work list --json --repo-dir <proj>` runs in proj
    Then the listed row alpha reads dirty 1

  @adr-17.8
  Scenario: The newest check-queue job is read when the list runs
    Given its rows are imported
    When `agentik work list --json --repo-dir <proj>` runs in proj
    Then the listed row alpha reads check-queue job none
    When a check-queue job j1 labelled alpha is recorded in the store
    And `agentik work list --json --repo-dir <proj>` runs in proj
    Then the listed row alpha reads check-queue job j1
    When a check-queue job j2 labelled alpha is recorded in the store
    And `agentik work list --json --repo-dir <proj>` runs in proj
    Then the listed row alpha reads check-queue job j2
