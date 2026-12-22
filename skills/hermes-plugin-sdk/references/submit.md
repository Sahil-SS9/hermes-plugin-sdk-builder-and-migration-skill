# Get a plugin into the Hermes catalog

A catalog entry is one small file in the hermes-agent repository, added by a pull request that a maintainer reviews. It points at one exact commit of your plugin.

Pushing, opening a pull request and publishing are public and in the user's name. Show the user what you are about to send, and wait for a yes.

## 1. Before you start

- `preflight.py PLUGIN_DIR` says `READY`, and you can explain every `REVIEW` line.
- The plugin is in a public repository that the user owns or mainly wrote.
- A Hermes release can run it. While `preflight.py` says that no release has `hermes_sdk`, stop here and wait.
- Search [the catalog](https://github.com/NousResearch/hermes-agent/tree/main/plugin-catalog) for the name and for plugins that do the same thing.

In the plugin's folder, commit and push everything, then note the commit:

```bash
git status --short        # must print nothing
git push
git rev-parse HEAD        # the 40 characters that go into the entry
```

## 2. Write the entry

Create `<name>.yaml`. The file name is the plugin's name.

```yaml
name: packing-list
repo: https://github.com/OWNER/packing-list
sha: 0123456789abcdef0123456789abcdef01234567
version: "1.0.0"
description: Keeps a packing list for each trip. Stores its data on this computer and uses no network.
maintainer: OWNER
tier: community
category: tools
requires_hermes: ">=X.Y.Z"
capabilities:
  provides_tools: [packing_list_add, packing_list_show]
  provides_hooks: []
  provides_middleware: []
  requires_env: []
```

- Copy `version`, `requires_hermes` and the `provides_*` lists from `plugin.yaml`. They have to match.
- `requires_env` is a list of plain names here, even if `plugin.yaml` has more detail.
- `category` is one of `desktop`, `memory`, `platform`, `web`, `tools`, `voice`, `automation`, `models` or `general`.
- Add `subdir` if the plugin is not at the top of the repository.
- Leave out `default` and `reviewed_scan_findings`, and keep `tier: community`. Those are for maintainers.
- The other fields are in the [entry schema](https://github.com/NousResearch/hermes-agent/blob/main/plugin-catalog/README.md#entry-schema).

## 3. Check it the way CI will

```bash
python3 scripts/preflight.py --entry ENTRY.yaml
```

Write the path of the entry in full. This checks the entry, clones the pinned commit from GitHub and runs every check on it, with the newest Hermes. On Linux it also runs the script that the catalog's CI runs. Add `--listed` if the plugin is already in the catalog and still uses `register(ctx)`.

## 4. Open the pull request

- One plugin for each pull request, on a new branch from the current `main` of `NousResearch/hermes-agent`.
- Change only `plugin-catalog/<name>.yaml`. CI refuses the pull request if it touches anything outside `plugin-catalog/` and `contributors/emails/`.
- Commit with the `...@users.noreply.github.com` address from the user's GitHub email settings. With any other address, CI also wants a file `contributors/emails/<address>` that contains the GitHub username.

Description:

```markdown
## What it does
Two sentences for a user.

## Hermes features it uses
Tools: ... Hooks: ... Commands: ...

## What it accesses
- Network: which services, and what is sent
- Files outside its own folder:
- Commands and background work:
- Credentials: which keys, and what for
- Usage reporting: none, or how the user turns it on

## Checks
Pinned commit: ...
preflight.py --entry: READY, on hermes-agent <commit it printed>
Review notes: each REVIEW line, with one sentence of explanation
```

Add screenshots for anything with a screen. Leave nothing out: something a reviewer finds that is not described counts against the plugin.

## 5. After it is open

- Read each failing check and fix the plugin, not the entry. Then push, put the new commit in `sha`, and update the description.
- Answer review questions on the pull request. A plugin that updates itself or patches Hermes is declined until its design changes.
- Do not rewrite the history of the pinned commit, now or later.

## Update a listed plugin

A new version is a new pull request that changes `sha`, `version` and anything else that is different. Run step 3 again first. The reviewer reads every commit between the two versions, so keep the history readable.
