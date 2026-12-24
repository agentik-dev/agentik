Feature: The sweep check refuses a sweeping git add or commit, past git's own options and never in a message
  Statements 31.1 to 31.3 of spec record 31. The sweep check, `agentik_core.git_sweep_guard`,
  the copy the plugin vendors, is called in a child interpreter on one shell line. The session's
  PreToolUse hook reads a sweep through its own rule in `lineguard`, so the module alone is held.

  @adr-31.1
  Scenario Outline: git's options with values before the subcommand are read past
    When the sweep check reads the line `git <option> add -A`
    Then it refuses the line, naming `git add -A`

    Examples:
      | option                    |
      | -C proj                   |
      | -c color.ui=never         |
      | --git-dir proj/.git       |
      | --git-dir=proj/.git       |
      | --work-tree proj          |
      | --work-tree=proj          |
      | --namespace beta          |
      | --namespace=beta          |
      | --super-prefix other/     |
      | --super-prefix=other/     |
      | --config-env core.x=X     |
      | --config-env=core.x=X     |

  @adr-31.1
  Scenario Outline: an option's value is never read as the subcommand
    When the sweep check reads the line `git <option> add status -A`
    Then it passes the line

    Examples:
      | option         |
      | -C             |
      | -c             |
      | --git-dir      |
      | --work-tree    |
      | --namespace    |
      | --super-prefix |
      | --config-env   |

  @adr-31.2
  Scenario Outline: a sweeping add or commit is refused, inside a cluster of short flags as well
    When the sweep check reads the line `<line>`
    Then it refuses the line

    Examples:
      | line              |
      | git add -A        |
      | git add -u        |
      | git add --all     |
      | git add --update  |
      | git commit -a     |
      | git commit --all  |
      | git commit -am x  |
      | git add -vA       |
      | git add -nu       |
      | git commit -qa    |

  @adr-31.3
  Scenario Outline: a commit whose message text holds a sweeping form is not refused
    When the sweep check reads the line `<line>`
    Then it passes the line

    Examples:
      | line                                 |
      | git commit -m "git add -A"           |
      | git commit -m 'git commit -a'        |
      | git commit -m "-a"                   |
      | git commit --message="git add --all" |
      | git commit -m -u                     |
      | git commit --message -a              |
      | git commit --message "git add -A"    |
