# LUMIN plugins

The official plugins for [LUMIN](https://github.com/SPARTACVSXIII/MeetLumin).
`lumin plugin install <name>` fetches them from here, at a commit the
LUMIN release names and checks against a hash, so a later change here
doesn't reach an older release.

- `plugins/<name>` is one plugin: its `plugin.toml`, its code and its README.
- `plugins/_lib` holds the helpers the plugins share. `plugins/sync-lib.sh`
  copies them into each plugin folder, since a plugin installs on its own.

## License

The plugins in this repository are MIT licensed: see [LICENSE](LICENSE).
LUMIN itself is licensed separately.

This repository is published from the LUMIN source: a change made here is
overwritten by the next publish.
