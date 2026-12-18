Feature: migrate moves a format-1 ledger by its own two steps
  Statement 13.1 of spec record 13: `migrate --plan`, then `migrate --import`, over a
  format-1 ledger, with PATH holding only a folder of stubs that record each start, and an
  audit hook in the tool's process and in its records resolver's child that records each
  program either starts by name or by path, with the PATH a start by name looks it up on.

  Background:
    Given a fixture home
    And a repository holding a format-1 ledger and its question file, committed
    And PATH holds only a folder of recording stubs

  @adr-13.1
  Scenario: plan, then import, start no other program
    When migrate --plan runs over the ledger
    Then it exits 0 and prints the plan of the entries in force
    When migrate --import runs over the ledger
    Then it exits 0
    And the ledger is a format-2 ledger with its decisions folder
    And no stub but git was started, and git only read
    And no program was started by path but the tool's own resolver child
