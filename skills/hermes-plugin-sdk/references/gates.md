# Every check, and how to pass it

`preflight.py` prints one of these section names beside each problem. Fix the plugin, never the check: hiding something from a check gets a plugin declined.

- **FAIL** stops the plugin. Catalog CI refuses it, or it would not work for users.
- **REVIEW** does not stop CI. A maintainer reads the same thing before merging, so fix it or explain it in the pull request.
- **NOT RUN** means nobody knows yet. Treat it as a fail until it has run.

| Section | Rule | Who checks |
|---|---|---|
| [manifest](#manifest), [requires-hermes](#requires-hermes) | 14 | CI |
| [dependencies](#dependencies) | 10, 14 | CI, then a reviewer |
| [capability-probe](#capability-probe), [declared-lists](#declared-lists), [tool-names](#tool-names) | 6 | CI |
| [python-sdk](#python-sdk) | none: a CI requirement for new Python plugins | CI |
| [security-scan](#security-scan) | 7 | CI, then a reviewer |
| [no-core-override](#no-core-override), [desktop-surface](#desktop-surface) | 9, 8 | CI |
| [no-self-updater](#no-self-updater), [readable-files](#readable-files) | 3, 17 | CI |
| [symlinks](#symlinks) | none: CI refuses them | CI |
| [both-hosting-modes](#both-hosting-modes), [tests](#tests), [data-folder](#data-folder) | none: users notice | `preflight.py` |
| [credentials](#credentials), [disclosure](#disclosure) | 11, 13 | a reviewer |
| [catalog-entry](#catalog-entry), [pinned-commit](#pinned-commit) | 2, 6, 14 | CI |
| [Checked by hand](#checked-by-hand) | 5, 12, 15, 16, 18, 19, 20 | a reviewer |

The rules are the numbered [admission rules](https://github.com/NousResearch/hermes-agent/blob/main/plugin-catalog/README.md#admission-policy). They change, so read them once before your first submission.

## manifest

`plugin.yaml` must parse and have `name`, `version` and `description`.

- Put quotes around the version. `version: 1.10` is the number 1.1 in YAML.
- `requires_env` names are upper case with underscores: `WEATHER_API_KEY`.
- Each key under `config_schema` maps to a mapping with a `type`: `tone: {type: str}`.
- Every address under `oauth:` starts with `https://`.
- `loadable` fails when nothing Hermes can load sits beside `plugin.yaml`. A Python plugin needs `__init__.py` there. A package laid out for pip needs `subdir` in the catalog entry, or a small wrapper folder.

## requires-hermes

`requires_hermes` is the oldest Hermes release that can run the plugin, such as `">=0.21.5"`. It must be true, must not be a date, and must not name a release that does not exist yet.

- A plugin on `hermes_sdk` needs the first release that contains the SDK. While `preflight.py` says no release has it (at present `hermes_sdk` is on main but in no release), keep building and testing, and hold the catalog entry.
- Write the same value in `plugin.yaml` and in the catalog entry.

## dependencies

List Python packages under `python_dependencies` in `plugin.yaml`, or in a `pyproject.toml` beside it. If both exist, `pyproject.toml` wins.

- **Install fails with a conflict.** Hermes pins some packages exactly, and those pins do not move. Widen your range to include Hermes' version, which is in `uv.lock` in the hermes-agent repository.
- **"has no upper bound".** Write `somepkg>=1.4,<2`. Use the oldest version that works as the lower end, not the newest.
- **"is an exact pin".** Use a range. An exact pin stops the plugin installing when Hermes moves that package.
- Direct URLs are not installed. A helper program that manages its own packages needs `python_runtime: external`.
- Prefer the standard library, `pydantic` and `services.http`. They are already there.

## capability-probe

CI imports the plugin on a machine with no settings, no secrets and no network access to rely on. An import error fails the plugin.

- `No module named ...`: declare the package under [dependencies](#dependencies).
- `No module named 'hermes_sdk'`: that Hermes has no SDK. See [requires-hermes](#requires-hermes).
- A key, file or service read at the top of the file: move it into `@plugin.setup` or into the function that needs it.
- `expected a synchronous function`: SDK tools are written with `def`, not `async def`.
- A message from pydantic names the argument it refused. Most SDK records take keyword arguments only.

## declared-lists

`provides_tools`, `provides_hooks` and `provides_middleware` in `plugin.yaml` must match what the code declares.

- Run `preflight.py PLUGIN_DIR --write-manifest`, then commit the result. Never edit the lists by hand.
- The hook names in the file are Hermes' older names, such as `pre_tool_call` for `tool.before_call`. That is expected.
- If a tool is missing from the list, its decorator did not run. Check that `__init__.py` imports the file it is in.

## python-sdk

Since 22 December 2026 `hermes_sdk` is on Hermes' main branch. New Python plugins in the catalog must use `hermes_sdk`, and nothing else from Hermes. CI warns loudly about a new Python plugin that does not use it for one week from the merge (or until a release ships the SDK), then rejects it.

| Message | Fix |
|---|---|
| `export plugin = hermes_sdk.Plugin() instead of legacy register(ctx)` | Write `from hermes_sdk import Plugin` and `plugin = Plugin()` in `__init__.py`, as a plain assignment |
| `legacy register(ctx) overrides the hermes_sdk declaration` | Remove `register`, or rename a helper that happens to have that name |
| `x.y: only public hermes_sdk imports are allowed` | Find the replacement in `assets/legacy-map.json`. If `x` is your own file, import it with a dot: `from .x import y` |
| `hermes_sdk.x.y: only public hermes_sdk imports are allowed` | The SDK has no such name. Look up events and their types in `hooks.md`, and the rest in the SDK reference (`SKILL.md` says where it is) |
| `private Hermes attribute` | Stop using names that start with `_` on objects Hermes gives you |
| `Stale provides_tools` | See [declared-lists](#declared-lists) |

- The check reads every Python file outside `tests/`, including scripts, type-only imports and imports inside `try`.
- `dashboard/plugin_api.py` is exempt, as long as no other file imports it.
- A plugin that is already in the catalog may stay on `register(ctx)`. A model-provider package added to it must use the SDK.

## tool-names

A tool may not share its name with a built-in tool. Start each name with your plugin's name: `weather_now`, not `search`. Renaming a tool that users already have is a breaking change, so say so in the release notes.

## security-scan

The scanner Hermes runs at install also runs here. A critical finding fails the plugin. A high finding passes with a warning that a maintainer reads.

- Look at the file and line first. In plugins that are already listed, most warnings come from words in documentation or comments: root commands, piping a download into a shell, system paths, tunnel services. Reword the sentence or drop it. A dangerous command quoted as an example counts as well, even in a string.
- Remove real problems: reading other programs' keys, printing the whole environment, running text as code, shell commands built from model output.
- Never split a string or encode it to get past the scanner. That is a reason to decline the plugin.
- If a finding is correct and harmless, leave it and explain it in the pull request. `reviewed_scan_findings` is for maintainers only.

## no-core-override

A plugin may not replace or patch any part of Hermes: no assigning to Hermes' modules or classes, no `setattr` on them, no `sys.modules[...] = ...`, no changing private tables. Use a hook, middleware or a provider. If none fits, open an [issue](https://github.com/NousResearch/hermes-agent/issues) describing what you need. This is a design problem, so fix it before anything else.

## desktop-surface

For `desktop/plugin.js`, only `@hermes/plugin-sdk` and `react` may be imported. No `eval`, no `new Function`, no scripts loaded from the web, and no reaching into the app's own page elements. See the [Desktop SDK guide](https://hermes-agent.nousresearch.com/docs/developer-guide/desktop-plugin-sdk).

## symlinks

A link in the repository points outside it. Replace the link with the real file.

## no-self-updater

A listed plugin never fetches and replaces its own code. Remove the updater from the catalog version. Users get new versions through `hermes plugins update`, after you change the pinned commit. CI looks for this in JavaScript and TypeScript, and reviewers look everywhere.

Downloading a separate tool is allowed only from its official source, pinned by checksum and [disclosed](#disclosure).

## readable-files

Reviewers must be able to read everything. Remove compiled programs and libraries, `.pyc` files, and archives that contain them, and add `__pycache__/` to `.gitignore`. If you cannot do without a compiled part, rule 17 explains how to build and attest it.

## both-hosting-modes

Users can run plugins inside Hermes (`plugins.isolation: in_process`, the default) or in a separate process (`host`). Catalog CI tests neither. `preflight.py` loads the plugin in a real Hermes both ways, set-up included.

- **Fails in both:** the message is from your own code, usually `@plugin.setup`. Remember that a new user has no settings or keys yet.
- **Fails only in `host`:** the plugin shares memory with Hermes or uses something that cannot cross to another process. Take what you need from `services` or from the event.
- **REVIEW for `host`:** some kinds, such as computer-use drivers, only run in process. Say so in the README.
- **NOT RUN:** that kind of plugin only loads once it is selected. Select it in a test profile and try it.

## tests

`preflight.py` runs `tests/` with pytest in the Hermes environment. If your tests need more, run them your own way. At a minimum, cover each tool's normal result and one failure. `build.md` shows how with `TestHost`.

## credentials

Read keys only with `services.secrets.get(NAME)`, and list each name under `requires_env` or `optional_env`. A direct read of the environment can return another profile's key. Never read `.env` files, Hermes' `auth.json`, or another program's login. For sign-ins use `services.oauth`.

## data-folder

`services.data_dir` is the plugin's own folder, but Hermes does not create it. Call `folder.mkdir(parents=True, exist_ok=True)` before the first write. Ask for the path inside each call, because it depends on the profile.

## disclosure

The README and the pull request say what a user would want to know before installing: services it contacts, files it reads outside its own folder, commands it runs, background work, and keys it stores. Usage reporting must be off until the user turns it on. Write "none" where there is none, as the scaffold does.

## catalog-entry

The entry file itself is wrong or does not match `plugin.yaml` at the pinned commit. `submit.md` has a template.

- `capabilities` lists exactly what `plugin.yaml` lists, with `requires_env` as plain names.
- `version` and `requires_hermes` match `plugin.yaml`. Put quotes around both.
- `tier` is `community`. Only maintainers set the other tiers, `default` and `reviewed_scan_findings`.
- Images are on GitHub and use the pinned commit in their address.

## pinned-commit

CI clones the repository at `sha` and runs everything above on it.

- The commit must be pushed, public and 40 characters long. A tag's own id is not a commit: use `git rev-parse HEAD`.
- It passed locally but fails here: something is not committed. Run `git status`.
- Never force-push over a pinned commit. Hermes removes entries whose commit has gone.

## Checked by hand

| Rule | What the maintainer looks for |
|---|---|
| 5 | You own the plugin's repository or are a main contributor |
| 12 | It never approves anything by itself. A question to the user ends cleanly when nobody can answer, for example in a scheduled run |
| 15, 16 | It is not a copy of a bundled plugin, nor a light fork of a listed one |
| 18 | Password-manager logins come from that company |
| 19, 20 | Nothing built around pirated content, or promoting a coin or token |
