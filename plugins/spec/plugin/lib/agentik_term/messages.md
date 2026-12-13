# Messages

This catalogue is the tool's own, not a vendored copy: scripts/sync wrote it once and never writes it again. Each message the tool prints through term is one item here, by its id (GUIDE section 10).

- `err.next`: next: `{command}`
- `usage.none`: agentik-spec: name a verb; agentik spec --help lists them
- `usage.verb`: agentik-spec: no verb '{word}'; agentik spec --help lists the verbs
- `usage.verb_shape`: agentik-spec: no verb by that name; agentik spec --help lists the verbs
- `usage.option`: agentik-spec: {verb} takes no option '{word}'; agentik spec {verb} --help
- `usage.option_shape`: agentik-spec: {verb} takes no such option; agentik spec {verb} --help
- `usage.describe`: agentik-spec: describe takes `describe --json` or `describe config --json [KEY]`
- `usage.prefix`: agentik-spec: install-cli --prefix wants a folder
- `usage.help`: agentik-spec: help takes at most one verb; agentik spec --help
- `usage.top_option`: agentik-spec: no option '{word}' here; agentik spec --help
- `usage.top_option_shape`: agentik-spec: no such option here; agentik spec --help
- `usage.version`: agentik-spec: version takes no word; agentik spec --help
