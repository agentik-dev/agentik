Feature: serve starts only in a served checkout, under one supervisor lock
  Statements 19.1 and 19.2 of spec record 19, proven through agentik-relay-serve's entry in a
  fixture checkout, with a stub claude first on PATH and every folder temporary.

  @adr-19.1
  Scenario Outline: serve refuses a checkout whose configuration does not set serve on
    Given a fixture checkout named proj whose configuration is <config>
    When serve runs over the checkout
    Then serve exits 2 naming the serve on switch
    And the stub claude was never called
    And serve made no state folder for the chain

    Examples:
      | config                                                                           |
      | absent                                                                           |
      | absent, with the user's layer setting serve on                                   |
      | serve timings with no switch, with the user's layer setting serve on as a switch |
      | a relay section with no serve                                                    |
      | serve on at the top level, with no relay section                                 |
      | serve off                                                                        |

  @adr-19.2
  Scenario Outline: the supervisor lock is a file of mode 0600
    Given a fixture checkout named proj whose configuration is serve on
    And the chain's lock file is <before>
    When serve runs over the checkout until its first answer
    Then serve exits 0
    And the chain's lock file is a plain file of mode 0600

    Examples:
      | before            |
      | absent            |
      | left at mode 0644 |

  @adr-19.2
  Scenario: a second holder is refused at once
    Given a fixture checkout named proj whose configuration is serve on
    And another process holds the chain's lock
    When serve runs over the checkout until its first answer
    Then serve exits 2 saying the lock is held by another process
    And serve returned within 10 seconds
    And the stub claude was never called

  @adr-19.2
  Scenario Outline: the supervisor's own lock refuses a second holder the pre-check missed
    Given a fixture checkout named proj whose configuration is serve on
    And another process holds the chain's lock <how>
    When serve runs over the checkout with its pre-check of the lock passing
    Then serve exits 2 saying the lock is held by another process
    And serve returned within 10 seconds
    And the stub claude was never called

    Examples:
      | how         |
      | exclusively |
      | shared      |

  @adr-19.2
  Scenario: a lock path that is a symbolic link is refused
    Given a fixture checkout named proj whose configuration is serve on
    And the chain's lock path is a symbolic link to a file outside the state folder
    When serve runs over the checkout until its first answer
    Then serve exits 2
    And the stub claude was never called
    And the link's target is unchanged
