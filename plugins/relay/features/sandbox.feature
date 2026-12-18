Feature: a builder's sandbox settings deny writes to the feature files and leave them readable
  Statement 20.1 of spec record 20. agentik_runner.sandbox_settings, vendored in plugin/lib/_vendor,
  is a library no verb reaches, so a step compiles a builder's settings in a child interpreter for
  a fixture repository and reads the document it returns.

  @adr-20.1
  Scenario: two tracked feature files are each denied a write and denied no read
    Given a fixture repository proj tracking features/login.feature and plugins/beta/features/pay.feature
    When a builder's sandbox settings are compiled for the repository with no gate pattern
    Then features/login.feature is in the settings' denyWrite list and in an Edit deny rule
    And plugins/beta/features/pay.feature is in the settings' denyWrite list and in an Edit deny rule
    And neither feature file is named by a read deny of the settings
    And a tracked file outside features is not in the denyWrite list
