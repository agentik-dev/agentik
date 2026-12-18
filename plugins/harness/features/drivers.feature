Feature: Drivers, external targets and the Auggie probe
  Statements of spec record 16, proven over the hooks, the CLI's driver flag, `exec` and its
  external targets, the Auggie usage probe and `band`, under the fixture home with stubs.

  Background:
    Given a fixture home

  @adr-16.1
  Scenario: the session id comes from the payload, not a parent variable
    Given a hook payload names a handed-over conversation while the parent variables name another
    Then the hook's notice names the payload's successor and not the other

  @adr-16.4
  Scenario Outline: each subcommand that takes a host accepts --driver
    When the subcommand line `<line>` is parsed
    Then its driver reads <driver>

    Examples:
      | line                                   | driver |
      | sync --driver claude                   | claude |
      | band --driver auggie                   | auggie |
      | quota --driver agy                     | agy    |
      | statusline --driver claude             | claude |
      | hook --driver agy PreInvocation        | agy    |
      | session --driver auggie                | auggie |
      | exec --driver claude -- run            | claude |

  @adr-16.7
  Scenario: exec hands a headless worker its prompt through --append-system-prompt
    Given a product repository whose target stub names an external checkout with a linked worktree
    When exec runs a headless worker at the checkout's root
    Then the stub claude was handed the target's prompt through --append-system-prompt

  @adr-16.12
  Scenario Outline: the target stub is found from the checkout's root, a subdirectory and a linked worktree
    Given a product repository whose target stub names an external checkout with a linked worktree
    When exec plans a run at the checkout's <where>
    Then the plan carries the target's prompt

    Examples:
      | where           |
      | root            |
      | subdirectory    |
      | linked worktree |

  @adr-16.13
  Scenario: two product roots matching the checkout are refused
    Given a product repository whose target stub names an external checkout with a linked worktree
    And a second product repository names the same checkout
    When exec plans a run at the checkout's root
    Then exec is refused with exit 2 as ambiguous

  @adr-16.14
  Scenario Outline: a target stub declaring a user-home-only key is refused naming the file and the line
    Given a product repository whose target stub names an external checkout with a linked worktree
    And the target stub's config declares "<key>" at line 2
    When exec plans a run at the checkout's root
    Then exec is refused with exit 2 naming the stub's config at line 2

    Examples:
      | key                  |
      | api_proxy_url        |
      | ca_path              |
      | api_enabled          |
      | write_repo_allowlist |
      | spend_cap_usd        |

  @adr-16.8
  Scenario: the Auggie probe opens no JavaScript bundle and makes no connection
    Given a stub auggie that reports no credit ratio
    And an Auggie JavaScript bundle is installed beside it
    When the Auggie usage is read under an audit hook
    Then no JavaScript file was opened and no connection made
    And no process was started but the stub auggie

  @adr-16.10
  Scenario: band to an interactive driver caller with no credit ratio
    Given a stub auggie that reports no credit ratio
    When band runs for the auggie driver as a driver caller in JSON
    Then band exits 3 reading available false

  @adr-16.11
  Scenario Outline: band to an unattended caller with no credit ratio
    Given a stub auggie that reports no credit ratio
    When band runs for the auggie driver as a <role> caller
    Then band exits 1 with remediation lines indented by four spaces that set no role variable

    Examples:
      | role    |
      | worker  |
      | service |
