Feature: gatesconfirm.confirm takes the owner's code at a terminal, and refuses an agent before it prompts
  Statements 28.1 to 28.6 of spec record 28. Each scenario calls `gatesconfirm.confirm` in a
  child interpreter under a fixture home; its terminal is a pseudo-terminal the child opens, and
  the process table, each process's executable and the ancestors are fixtures. By default the
  terminal is a person's: a login shell whose parent is the terminal application, no agent's
  variable set and no agent among the ancestors.

  @adr-28.1
  Scenario Outline: an agent's variable refuses before the terminal is opened
    Given the confirmation's environment holds <name>
    When the confirmation runs
    Then it is refused, saying "this runs inside an agent's session (the environment holds <name>)"
    And nothing was written to the terminal
    And the terminal was never opened

    Examples:
      | name                     |
      | CLAUDECODE               |
      | CLAUDE_CODE_SESSION_ID   |
      | GEMINI_CLI               |
      | ANTIGRAVITY_AGENT        |
      | AUGMENT_SESSION          |
      | AGENTIK_DRIVER           |
      | AGENTIK_ROLE             |
      | CLAUDE_AGENT_SDK_VERSION |

  @adr-28.2
  Scenario Outline: an agent among the ancestors refuses before the terminal is opened
    Given the confirmation's ancestors are zsh, <agent> and login
    When the confirmation runs
    Then it is refused, saying "this runs inside an agent's session (an ancestor process is"
    And nothing was written to the terminal
    And the terminal was never opened

    Examples:
      | agent  |
      | claude |
      | Claude |
      | agy    |
      | auggie |

  @adr-28.3
  Scenario Outline: an agent process attached to the terminal refuses before the prompt
    Given an agent process <path> is attached to the pseudo-terminal
    When the confirmation runs
    Then it is refused, saying "is attached to that terminal"
    And nothing was written to the terminal

    Examples:
      | path                                |
      | /opt/proj/bin/claude                |
      | /opt/proj/share/claude/versions/2.1 |
      | /opt/proj/bin/auggie                |

  @adr-28.4
  Scenario Outline: a session leader whose parent is neither a login process nor a terminal refuses before the prompt
    Given the terminal's session leader is a child of <parent>
    When the confirmation runs
    Then it is refused, saying "is not shown to be a user's terminal session"
    And nothing was written to the terminal

    Examples:
      | parent                 |
      | /usr/bin/python3       |
      | /opt/homebrew/bin/tmux |
      | /usr/bin/script        |
      | /opt/homebrew/bin/node |

  @adr-28.5
  Scenario: the code shown, typed once, is taken
    Given the answer typed at the terminal is "CODE\n"
    When the confirmation runs
    Then it is confirmed
    And the terminal showed one prompt with one code of 6 characters

  @adr-28.5
  Scenario: a wrong answer refuses, and the right code typed after it is not read
    Given the answer typed at the terminal is "000000\nCODE\n"
    When the confirmation runs
    Then it is refused, saying "the answer was not the code shown at the terminal"
    And the terminal showed one prompt with one code of 6 characters

  @adr-28.5
  Scenario: with no controlling terminal the code is asked nowhere else
    Given the process has no controlling terminal
    When the confirmation runs
    Then it is refused, saying "there is no terminal to ask at (/dev/tty"

  @adr-28.6
  Scenario Outline: no refusal names a checkout command that discards work
    Given the refusal case is <case>
    When the confirmation runs
    Then it is refused
    And no line of the refusal or the terminal holds a command that discards work

    Examples:
      | case                         |
      | an agent's variable          |
      | an agent ancestor            |
      | an agent on the terminal     |
      | a parent that is no terminal |
      | a wrong answer               |
      | no terminal                  |
      | an unread terminal           |
      | an unread process table      |
      | an unnamed terminal device   |
