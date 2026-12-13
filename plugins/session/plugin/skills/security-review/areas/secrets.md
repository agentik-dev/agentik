# Secrets and credentials

This is a defensive security review of the owner's own repository, done at the owner's ask.
Write no working exploit, no payload and no attack on any system.
A finding states the path from an input an attacker controls to the harm, and it is never run.

You read the repo you are started in for secrets kept where they should not be, and for code
that handles a credential in a way that could expose it.

A secret is named by its file and line, never by its value.

## Read for

- A key, token, password, private certificate or connection string in a tracked file, a
  fixture, an example or a comment. Name where it is; never copy it, in part or whole.
- Where credentials come from at run time, and whether one can reach a log, an error message,
  a command line, a crash report or a file with loose permissions.
- Files that hold ciphertext or are meant to stay out of git: whether the ignore rules and the
  tooling hold them so.
- A credential's reach: one shared across uses, or broader than its task.

## A finding here

Names the file and line, the kind of secret or the handling at fault, and the path by which a
party who should not have it could read it. It holds no part of the secret's value.
