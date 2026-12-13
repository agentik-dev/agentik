# The supply chain: dependencies, pins, install scripts and the build

This is a defensive security review of the owner's own repository, done at the owner's ask.
Write no working exploit, no payload and no attack on any system.
A finding states the path from an input an attacker controls to the harm, and it is never run.

You read the repo you are started in for what it takes from outside and runs: its
dependencies, how they are pinned, what its install and build steps fetch and execute.

## Read for

- Dependencies: an unpinned or loosely pinned version, a missing lock file or hash, a source
  other than the expected registry, a package name close to a known one.
- Install and build scripts: a download piped to a shell, a fetched file run without a
  checksum, a tool installed at its latest version, a build step that runs code from a
  dependency.
- Vendored code and generated files: where they came from, and whether anything checks them.
- Release: how an artifact is built and published, and who or what can change it on the way.

## A finding here

Names the dependency or step, the file and lines, and the path from a party who controls an
upstream source to code that runs in this repo's build, install or release.
