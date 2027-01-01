# Changelog

## Unreleased

- Fix: a copy of Hermes downloaded before a release never got its tag, so it reported an old version and refused plugins that require that release.
- `hermes_sdk` shipped in Hermes 1.1.0: the docs say so, and `new_plugin.py` sets `requires_hermes: ">=1.1.0"` by default.
- Added the traps found while moving eleven plugins to the SDK, and the `delete_declared_secret` and `request_approval` mappings.

## 0.1.3 (22 December 2026)

- `hermes_sdk` reached Hermes' main branch (pull request 173060). The scripts check against main and no longer fetch the pull request.
- The status text now says that no Hermes release has the SDK yet, and that the catalog warns for one week about new Python plugins on the old API before rejecting them.

## 0.1.2 (22 December 2026)

- Fixed: `preflight.py --entry` stopped with an error on Mac and Windows. This was new in 0.1.1.

## 0.1.1 (22 December 2026)

- Fixed: a plugin in a folder that the git repository around it ignores, such as `~/.hermes/plugins` inside a repository for settings, was read as empty.
- Fixed: new files elsewhere in that repository were copied along with the plugin.
- When git ignores a file the plugin cannot do without, such as `plugin.yaml`, the result says so.

## 0.1.0 (22 December 2026)

First version, for the `hermes_sdk` 0.1.0 beta.
