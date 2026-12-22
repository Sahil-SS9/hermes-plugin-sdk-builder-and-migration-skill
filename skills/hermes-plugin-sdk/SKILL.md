---
name: hermes-plugin-sdk
description: Build or migrate Hermes plugins that pass catalog checks.
version: 0.1.3
author: Sahil Saghir (Sahil-SS9), Hermes Agent
license: MIT
platforms: [linux, macos, windows]
metadata:
  hermes:
    tags: [Plugins, SDK, Migration, Validation, Catalog]
---

# Hermes Plugin SDK

Build a Hermes plugin on the Python SDK (`hermes_sdk`), or move an existing `register(ctx)` plugin to it, and prove that it passes the checks of the Hermes plugin catalog before a maintainer sees it.

The scripts run Hermes' own checks in a private copy of Hermes. They do not use or change the installed one.

**Status:** `hermes_sdk` is on Hermes' main branch since 22 December 2026 ([pull request 173060](https://github.com/NousResearch/hermes-agent/pull/173060)) and no Hermes release includes it yet. The scripts check against main. Build and test now: a plugin on the SDK can be listed once a release has it, and `preflight.py` says when that is and which `requires_hermes` to set. Since the merge, the catalog warns for one week about new Python plugins that use the old API, then rejects them. Plugins that are already listed may stay on `register(ctx)`: check one of those with `preflight.py PLUGIN_DIR --listed`.

## When to Use

- The user wants a new Hermes plugin: a tool, hook, command, provider or chat platform
- An existing plugin has to move from `register(ctx)` to `hermes_sdk`
- A plugin fails `hermes plugins validate` or the catalog's checks
- The user wants a plugin in the Hermes catalog, or a new version of a listed one

Don't use it for Desktop-only plugins, which have their own SDK, for MCP servers, or for changes to Hermes itself.

## Rules

1. A plugin is ready when `preflight.py` says `READY` after the last change. Reading the code is not enough.
2. Fix the plugin, never the check. Do not hide, split or encode anything to get past a scan.
3. `NOT RUN` is not a pass.
4. If the SDK has no way to do something, stop and tell the user. Workarounds get plugins declined.
5. Ask the user before you drop a feature, rename something people already use, push, publish or open a pull request.

## Files

Run the scripts from `${HERMES_SKILL_DIR}`. If that is not filled in, it is the folder that holds this file. The user's files are somewhere else, so write their paths in full: `PLUGIN_DIR` below is the folder with `plugin.yaml`. The scripts need git, Python 3.11 or newer, about 2 GB of disk space and a network connection. On Windows, write `python` instead of `python3`.

| File | Use it to |
|---|---|
| `scripts/new_plugin.py` | Start a plugin that passes every check from the first run |
| `scripts/preflight.py` | Run every check, locally or on a pushed commit |
| `scripts/inventory.py` | List what an old plugin uses and what replaces it |
| `scripts/port_tools.py` | Write the typed version of an old plugin's tools |
| `scripts/compare.py` | Prove that a migration lost nothing |
| `references/build.md` | Copy a working example of each kind of plugin |
| `references/hooks.md` | Find an event, its fields and the answers it takes |
| `references/migrate.md` | Move an existing plugin, step by step |
| `references/gates.md` | Fix a failed check |
| `references/submit.md` | Get a plugin into the catalog |
| `assets/legacy-map.json` | Look up one old name. `inventory.py` reads it for you |

The complete SDK reference comes with the private copy of Hermes, in the version that the checks use. After the first run it is in `~/.cache/hermes-plugin-preflight/hermes-agent/apps/docs/content/en/developer-guide/plugins/sdk/`.

## Build a new plugin

1. **Agree on the plugin.** Write one sentence on what the user gets, and list the parts it needs. Compare the list with "What the SDK does not cover" in `references/build.md`. Done when every part has an example there.
2. **Create it.** `python3 scripts/new_plugin.py NAME --description "One sentence." --dir PARENT_DIR`. The new folder `PARENT_DIR/NAME` is your `PLUGIN_DIR`. Keep it out of the skill's own folder, which is replaced when the skill is updated.
3. **Check it before you change anything.** `python3 scripts/preflight.py PLUGIN_DIR`. Done when it says `READY`, which proves that your set-up works.
4. **Write the real thing**, one part at a time, starting from the examples in `references/build.md`. For each tool, test one normal result and one failure.
5. **Check again.** `python3 scripts/preflight.py PLUGIN_DIR --write-manifest`. Each problem names a section of `references/gates.md`. Fix, and repeat until it says `READY`.
6. **Try it.** `READY` means that Hermes accepts the plugin, not that it does its job. Call each tool with real input. If it contacts a service, ask the user before you use their key.
7. **Finish the README.** Say what the plugin reads, sends, stores and runs.

## Move an existing plugin

1. **Look first.** `python3 scripts/inventory.py PLUGIN_DIR` lists each part of the old API with its replacement. `MOVE` means that all of them have one. For `STAY`, talk to the user before you write code.
2. **Follow `references/migrate.md` from step 2 to the end.** Keep the old version beside the new one, let `port_tools.py` write the tools, and keep every name and setting.
3. **Prove it.** Done when `python3 scripts/compare.py OLD_DIR PLUGIN_DIR` says `SAME`, or the user has agreed to each difference, and `preflight.py` says `READY`.

## Submit it

Follow `references/submit.md`. Its last check is `python3 scripts/preflight.py --entry ENTRY.yaml`, which does what the catalog's CI does, on the pushed commit.

## Read the result

| Word | Exit code | Meaning |
|---|---|---|
| `READY` | 0 | Every check passed. Read the `REVIEW` lines: a maintainer will |
| `NOT READY` | 1 | At least one `FAIL` |
| `NOT CHECKED` | 3 | Something could not run, so nobody knows. Often the network or a missing program |

## Pitfalls

- **The first run is slow.** It downloads Hermes and its packages. Allow ten minutes, or run it in the background. Later runs take about 20 seconds, or a minute or two when Hermes has changed.
- **Hermes changes every day.** The scripts keep one version for six hours so that results stay the same while you work. `--fresh` updates sooner, and `--entry` always uses the newest.
- **The scripts run the plugin's code.** Use them only on code the user trusts.
- **`hermes plugins validate` alone misses things.** It uses whatever version is installed, and it never runs `@plugin.setup` or the separate plugin process.
- **A second run waits for the first.** They share one private Hermes.
- **Uncommitted files count locally, not in the catalog.** That is why the last check uses the pushed commit.

## Done when

- [ ] `preflight.py` says `READY` on the final files, and you can explain every `REVIEW` line
- [ ] Each tool has a test for a normal result and a failure
- [ ] For a migration, `compare.py` says `SAME` or the user agreed to each difference
- [ ] The README says what the plugin accesses
- [ ] You told the user what you did not try, such as a real call to a service
