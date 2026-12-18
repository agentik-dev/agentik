Feature: accept previews in memory and writes only on a code typed at a terminal of your own
  Statements 15.3, 15.8, 15.9, 15.10 and 15.15 of spec record 15, over two repositories with
  format-2 ledgers: north with drafts 3 and 5, south with draft 10. A terminal is a
  pseudo-terminal whose driver left its parent first, so no process of the run is an
  ancestor of the tool; the tool's standard input is /dev/null. Under a grandparent, the
  driver starts a process with a name of no agent, which starts the tool; under an 8-level
  ancestor, a chain of seven such processes stands between the driver and the tool.

  Background:
    Given a fixture home
    And two repositories, north with drafts 3 and 5 and south with draft 10, committed

  @adr-15.3
  Scenario: accept --preview over two ledgers writes no file
    When accept runs over both ledgers with --preview, each write of its process recorded
    Then it exits 0 and prints one batch digest
    And it previews each draft's decision in its ledger's fold
    And no file or folder under the fixture's home, state, config, temp or repositories folders changed
    And its process wrote, made, renamed or removed no path anywhere

  @adr-15.8
  Scenario: the terminal challenge takes the one code it shows
    When the terminal challenge runs in a child at a terminal, and the code is typed
    Then the terminal showed one prompt with a code of 6 characters of the code alphabet
    And the code is in neither standard output nor standard error
    And the challenge confirmed

  @adr-15.8
  Scenario Outline: a wrong answer is refused with no second attempt
    When the terminal challenge runs in a child at a terminal, and <wrong> is typed, then the right one
    Then the terminal showed one prompt with a code of 6 characters of the code alphabet
    And the challenge refused the answer

    Examples:
      | wrong                               |
      | a wrong code                        |
      | an empty line                       |
      | the code with one character changed |

  @adr-15.9
  Scenario Outline: an agent's variable refuses the batch before any prompt
    When the batch accept runs at a terminal under a parent named typist with <variable> set
    Then the batch is refused naming the variable <variable>
    And the terminal showed no prompt
    And no file under the two repositories changed

    Examples:
      | variable       |
      | CLAUDECODE     |
      | AGENTIK_DRIVER |
      | GEMINI_CLI     |

  @adr-15.10
  Scenario Outline: an agent among the ancestors refuses the batch before any prompt
    When the batch accept runs at a terminal under a <kin> named <agent> with no agent's variable set
    Then the batch is refused naming the ancestor <agent>
    And the terminal showed no prompt
    And no file under the two repositories changed

    Examples:
      | kin         | agent  |
      | parent      | claude |
      | parent      | agy    |
      | parent      | auggie |
      | grandparent | claude |
      | 8-level ancestor | claude |

  @adr-15.10
  Scenario: a parent named as no agent lets the batch reach its prompt
    When the batch accept runs at a terminal under a parent named typist with no agent's variable set
    Then the terminal showed one prompt with a code of 6 characters of the code alphabet
    And the batch is refused for the wrong code
    And no file under the two repositories changed

  @adr-15.15
  Scenario: a confirmed batch stages each replacement file in its ledger's folder
    When the batch accept runs at a terminal with each rename recorded, and the code is typed
    Then it exits 0 and the three drafts are accepted
    And each file the batch wrote was renamed into place from a temp file beside it
    And each file the batch made or changed under the two repositories was renamed into place
    And each file renamed into place held, as staged, the bytes the file holds at the end
    And each ledger's files were written
