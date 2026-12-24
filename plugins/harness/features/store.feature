Feature: The store's connection, and who opens it
  Statements 11.2, 11.3, 17.1, 17.2, 17.10 and 23.1, proven over `agentik_core.state_db` in a
  child interpreter and over the store verbs run as `agentik-harness <verb>`. A fake of SQLite,
  where one is named, lives in the child alone.

  Background:
    Given a fixture home

  @adr-11.2
  Scenario: A connection waits 1500 milliseconds on a busy store
    When a store opened by state_db.open answers PRAGMA busy_timeout
    Then the answer is 1500

  @adr-23.1
  Scenario: A writable connection is in WAL mode
    When a store opened by state_db.open answers PRAGMA journal_mode
    Then the answer is wal

  @adr-23.1
  Scenario: A writable open where SQLite answers another journal mode is unavailable
    When state_db.open makes a writable store where SQLite answers journal mode delete
    Then the open raises Unavailable naming the mode

  @adr-11.3
  Scenario Outline: A hook opens no store, present or absent
    Given <store>
    When the hook event <event> runs with each SQLite open logged
    Then no SQLite connection named a file, and the state path's folder is unchanged

    Examples:
      | event            | store                          |
      | SessionStart     | a store made at the state path |
      | UserPromptSubmit | a store made at the state path |
      | PreInvocation    | a store made at the state path |
      | PreToolUse       | a store made at the state path |
      | PostToolUse      | a store made at the state path |
      | Stop             | a store made at the state path |
      | SessionStart     | a records repository proj      |
      | Stop             | a records repository proj      |

  @adr-11.3
  Scenario: A hook leaves an absent store absent
    When the hook event SessionStart runs with each SQLite open logged
    Then no SQLite connection named a file, and the state path's folder is unchanged
    And no file is at the state path

  @adr-17.1
  Scenario Outline: A store verb opens the store its environment names
    Given a records repository proj
    And the <which> store path is made
    When `agentik <verb>` runs in proj with each SQLite open logged
    Then the store opened is that path, and no other

    Examples:
      | verb                 | which |
      | work list --json     | set   |
      | work list --json     | XDG   |
      | work list --json     | home  |
      | findings list --json | set   |
      | findings list --json | XDG   |
      | findings list --json | home  |
      | state export --json  | set   |
      | state export --json  | XDG   |
      | state export --json  | home  |
      | repo status --json   | set   |
      | repo status --json   | XDG   |
      | repo status --json   | home  |
      | search proj --json   | set   |
      | search proj --json   | XDG   |
      | search proj --json   | home  |

  @adr-17.2
  Scenario Outline: A verb refuses an old SQLite or one without FTS5
    Given a records repository proj
    And a store made at the state path
    When `agentik work list --json` runs in proj where SQLite <sqlite>
    Then the verb exits <exit>

    Examples:
      | sqlite        | exit |
      | is 3.53.0     | 2    |
      | is 3.53.99    | 2    |
      | is 3.54.0     | 0    |
      | has no FTS5   | 2    |
      | is as linked  | 0    |

  @adr-17.10
  Scenario: A review report's row holds its digest
    Given a store made at the state path
    When a review report is indexed by state_db.add_review_artifact
    Then the row holds the SHA-256 of the report's bytes
