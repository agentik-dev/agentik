Feature: Each driver's usage has a cache file of its own
  Statement 13.3 of spec record 13, proven over the status bar's cache writer
  `statusline._cache_usage_doc` in a child interpreter.

  Background:
    Given a fixture home

  @adr-13.3
  Scenario: Antigravity usage lands in agy-usage.json, apart from another cache
    Given the state folder holds an Auggie usage cache
    When the status bar caches an Antigravity usage document
    Then the state folder's agy-usage.json holds that document
    And the Auggie usage cache is unchanged
    And no other file of the state folder was written
