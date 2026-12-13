@milestone-2
Feature: Diagnostics for operators

  @adr-9.1
  Rule: Only an administrator's UID reads a job dump

    Scenario: A UID outside the list is refused
      Given spoold runs with admin_uids holding 501
      When UID 502 requests Diag.Dump on admin.sock
      Then the reply is the error "not_admin"

  @adr-9 @reverses-adr-3.1
  Rule: No TCP listener serves diagnostics

    Scenario: A configuration that names the old listener
      When spoold loads a configuration holding debug_listen
      Then it exits 2 and names the key
