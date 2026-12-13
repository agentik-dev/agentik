# Design axes

The design choices a preferences survey asks about, one part per axis: the two or three designs a person chooses between, one sentence each, and where the choice comes up. No design is marked as the better one. A file `preferences/axes.md` in the records folder of a repo's, a tree's or the user's ledger replaces this one whole, and `agentik decisions prefs --axes` prints the file in effect.

## 1. Files or a service
- Keep the state in plain files under one directory.
- Keep the state in an embedded database.
- Keep the state in a separate service that the tool connects to.

Shows in: where a tool keeps its state, its history and its cache.

## 2. Flags or a configuration language
- Configure the tool with command-line flags and environment variables.
- Configure the tool with a file in a configuration language.

Shows in: a new setting of a tool or a service.

## 3. Own code or a dependency
- Write the code the project needs inside the project.
- Depend on an existing library or tool for that code.

Shows in: a parser, a client, a file format or an algorithm that a library provides.

## 4. Stop on failure or continue degraded
- Stop at the first failure and report it.
- Continue with reduced function and report what was skipped.

Shows in: a missing file, a service that does not answer, or a step that fails at run time.

## 5. Refuse malformed input or repair it
- Refuse malformed input and name what is wrong with it.
- Repair malformed input where the intent is clear, and report the repair.

Shows in: a configuration file, a log line or a request that does not parse.

## 6. The case at hand or a general mechanism
- Build for the case at hand and generalise when a second case arrives.
- Build a general mechanism of which the case at hand is one use.

Shows in: a second caller, a plugin interface, or a setting that may vary.

## 7. Keep the old interface or change it once
- Keep the old interface working beside the new one.
- Change the interface once and update every caller with it.

Shows in: a renamed flag, a changed file format or a changed API.

## 8. Output for a person or for a program
- Print output for a person by default, with a flag for output a program parses.
- Print output a program parses by default, with a flag for output for a person.

Shows in: a command's default output, its messages and its exit codes.

## 9. Measure before optimising or design for speed
- Write the plain version first, measure it, and optimise what the measurement shows.
- Choose the data structures and algorithms for speed from the start.

Shows in: a loop over many records, a cache, or a call made on every request.

## 10. Deny by default or allow inside the boundary
- Deny every access that is not granted explicitly.
- Allow access inside a trusted boundary and check it where the boundary is crossed.

Shows in: file permissions, network access, or the scope of a token.

## 11. One platform or every platform
- Support one platform and use its own features.
- Support every platform the users run, through portable code.

Shows in: a path, a shell command, a system call or a package.

## 12. A manual step with a check or an automated job
- Leave the step to a person and check the result afterwards.
- Run the step as an automated job.

Shows in: a release, a backup, a migration or a certificate renewal.
