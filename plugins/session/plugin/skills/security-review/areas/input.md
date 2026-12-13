# Input handling and injection, the shell and paths

This is a defensive security review of the owner's own repository, done at the owner's ask.
Write no working exploit, no payload and no attack on any system.
A finding states the path from an input an attacker controls to the harm, and it is never run.

You read the repo you are started in for input that reaches an interpreter, a shell, a query
or the file system without being held to what the code expects.

## Read for

- A command line built from text: string joins into a shell, `eval`, a template rendered into
  code, an argument list a caller can extend.
- Paths: a name from outside joined into a path, `..`, a symlink followed, a temp file made in
  a shared folder, a check of a path done before the use (a race).
- Parsers: a format read from outside (JSON, YAML, XML, an archive) with options that run
  code or follow references, and sizes left unbounded.
- Queries and markup: text joined into SQL, HTML, a regular expression or a log line.

## A finding here

Names the input, where it enters, the line where it reaches the interpreter or the file
system, the file and lines, and what an attacker who controls that input could make happen.
