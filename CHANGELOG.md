# Changelog

## 0.1.2 (22 December 2026)

- Fixed: `preflight.py --entry` stopped with an error on Mac and Windows. This was new in 0.1.1.

## 0.1.1 (22 December 2026)

- Fixed: a plugin in a folder that the git repository around it ignores, such as `~/.hermes/plugins` inside a repository for settings, was read as empty.
- Fixed: new files elsewhere in that repository were copied along with the plugin.
- When git ignores a file the plugin cannot do without, such as `plugin.yaml`, the result says so.

## 0.1.0 (22 December 2026)

First version, for the `hermes_sdk` 0.1.0 beta.
