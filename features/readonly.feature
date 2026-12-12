Feature: A verb leaves the repo it reads unchanged
  Statement 1.1 of spec record 1, proven over check, the verb with the most writers below it.

  Background:
    Given the two tools are stubs that report a finding for each checker

  @adr-1.1
  Scenario: check over a repo with a finding for each checker changes no byte
    Given a repo with a finding for each checker
    When check runs over the repo in json form
    Then check exits 1 with a failure from each of the nine checkers
    And no file or folder of the repo changed

  @adr-1.1
  Scenario Outline: check in each output form changes no byte
    Given a repo with a finding for each checker
    When check runs over the repo in <form> form
    Then check exits 1
    And no file or folder of the repo changed

    Examples:
      | form |
      | json |
      | text |
