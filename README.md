# Hermes Plugin SDK Builder and Migration Skill

[![CI](https://github.com/Sahil-SS9/hermes-plugin-sdk-builder-and-migration-skill/actions/workflows/ci.yml/badge.svg)](https://github.com/Sahil-SS9/hermes-plugin-sdk-builder-and-migration-skill/actions/workflows/ci.yml)
[![License: MIT](https://img.shields.io/badge/license-MIT-blue.svg)](LICENSE)

A skill for [Hermes Agent](https://github.com/NousResearch/hermes-agent). It teaches your agent to build a plugin on the new Python SDK, or to move your existing plugin to it, and runs the plugin catalog's own checks before you submit.

- **Build:** start from a plugin that already passes every check, then make it yours.
- **Migrate:** find out what has to change, let a script write the typed tools, and prove that nothing was lost.
- **Submit:** run the same check as catalog CI on the exact commit you are about to send.

## Install

```bash
hermes skills install Sahil-SS9/hermes-plugin-sdk-builder-and-migration-skill/skills/hermes-plugin-sdk
```

Then ask your agent in your own words:

> Build a Hermes plugin that keeps a packing list for each trip.

> Move my plugin in ~/code/trip-notes to the new Hermes SDK. Keep everything working for existing users.

> Catalog CI refused my plugin. Find out why and fix it.

## What a check looks like

```text
$ python3 scripts/preflight.py trip-notes
Checked against hermes-agent 9525080bbd2b (2026-12-22), with the Python SDK

FAIL  Python SDK
    storage.py:4 hermes_constants.get_hermes_home: only public hermes_sdk imports are allowed
    How to fix: references/gates.md#python-sdk

REVIEW  rule 14
    no Hermes release has hermes_sdk yet. Hold the catalog entry until one does, then set requires_hermes to that release
    How to fix: references/gates.md#requires-hermes

REVIEW  rule 10
    'httpx>=0.28' has no upper bound; reviewers ask for one
    How to fix: references/gates.md#dependencies

Passed (22): symlinks, no self-updater, readable files only, manifest is current, ...

NOT READY: 1 failed, 0 not run, 2 to read before you submit
```

`FAIL` stops a plugin. `REVIEW` is what a maintainer will ask about. If something could not be checked, the result is `NOT CHECKED`, never `READY`.

## What is inside

| Part | What it does |
|---|---|
| `new_plugin.py` | Creates a plugin with a manifest, tests and README that passes from the first run ([example](examples/packing-list)) |
| `preflight.py` | Runs Hermes' validator and the catalog's extra checks. Also loads the plugin in a real Hermes, inside the main process and in a separate one, and runs its tests |
| `inventory.py` | Lists every part of the old API a plugin uses, with its replacement, and says whether it can move |
| `port_tools.py` | Loads the old plugin and writes typed versions of the tools it registers |
| `compare.py` | Loads the old and the new version and lists everything that went missing or changed |
| Guides | Complete examples of every kind of plugin, all 55 hook events, a step-by-step migration, a fix for every failed check, and how to submit |

The replacement list has an answer for 97 plugin methods, 54 hooks and 90% of the Hermes imports that plugins in the catalog make: what replaces it, or that nothing does yet.

The tool writer was run on 75 plugins from the catalog, with 514 tools between them. Every file it wrote loads. For 72 plugins the result matches the original with nothing to adjust. For the other three it says what to look at, such as handlers that use `async`.

## How it works

The scripts download Hermes into a private folder (`~/.cache/hermes-plugin-preflight`, about 2 GB) and set it up with the scripts that Hermes' own CI uses. Your installed Hermes, its settings and its plugins are not used or changed. Delete that folder to remove everything. The first run takes a few minutes. Later runs take about 20 seconds, or a minute or two when Hermes itself has changed.

You need git, Python 3.11 or newer and a network connection. Hermes and the packages come from GitHub and PyPI. The scripts upload nothing and collect no usage data.

Checking a plugin runs its code, so only check code you trust.

## Is the SDK out yet?

`hermes_sdk` is on Hermes' main branch since 22 December 2026 ([pull request 173060](https://github.com/NousResearch/hermes-agent/pull/173060)). The scripts check against the main branch by themselves. No Hermes release includes it yet (the newest is v1.0.8).

- A plugin on the SDK can be listed once a Hermes release includes it. `preflight.py` says when that is, and which `requires_hermes` to set.
- Since the merge, the catalog puts a loud warning on a new Python plugin that uses the old API for one week (or until a release ships the SDK, if sooner). After that it rejects it. New plugins should use the SDK.
- Plugins that are already listed may stay on `register(ctx)`: check one of those with `preflight.py YOUR_PLUGIN --listed`.

## Without an agent

The scripts are plain Python and work by themselves:

```bash
git clone https://github.com/Sahil-SS9/hermes-plugin-sdk-builder-and-migration-skill
cd hermes-plugin-sdk-builder-and-migration-skill/skills/hermes-plugin-sdk
python3 scripts/new_plugin.py packing-list --description "Keep a packing list for each trip." --dir ~/code
python3 scripts/preflight.py ~/code/packing-list
```

## Something wrong?

If catalog CI refuses a plugin that `preflight.py` called `READY`, that is a bug in this skill. Please [open an issue](https://github.com/Sahil-SS9/hermes-plugin-sdk-builder-and-migration-skill/issues) with both outputs.

To work on the skill itself:

```bash
python3 -m pytest tests          # seconds, needs only pytest
python3 tests/real_checks.py     # about ten minutes, against the real Hermes
```

The second one checks every example in the guides, 26 plugins that are broken or special in one way, a migration, and that the guides and the real SDK still name the same things. CI runs it on each change and once a week, because Hermes moves quickly.

## Licence

[MIT](LICENSE). A community project, not affiliated with Nous Research.
