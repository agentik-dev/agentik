# Trust boundaries and authorization

This is a defensive security review of the owner's own repository, done at the owner's ask.
Write no working exploit, no payload and no attack on any system.
A finding states the path from an input an attacker controls to the harm, and it is never run.

You read the repo you are started in for the places where it trusts something it should not:
where a request, a caller, a file or a message crosses from a party the code does not control
to one it does, and what the code checks there.

## Read for

- Each boundary: a network listener, a command line, a hook, a webhook, a file another
  program writes, an environment variable, a token or a certificate.
- Who may do what: each action that changes state or reads private data, and the check that
  stands before it. A check done on the caller's side alone, or done after the act, counts.
- Defaults: what an unset option, an empty list or a missing file allows.
- Privilege: what runs with more rights than its task needs, and what a lower-trust part can
  make a higher-trust part do on its behalf.

## A finding here

Names the boundary, the check that is missing or weak, the file and lines, and the path from
an input across that boundary to an action the input's sender should not be able to cause.
