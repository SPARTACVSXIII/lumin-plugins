#!/bin/sh
# Vendor the shared helpers of plugins/_lib into the plugin directories that
# import them (plugin dirs are installed standalone; the dir hash covers the
# copy): lumin_channel.py for channel plugins, lumin_memory.py for memory
# plugins (which import lumin_rpc themselves), lumin_rpc.py for tool,
# hook and command plugins.
set -eu
here=$(cd "$(dirname "$0")" && pwd)
for d in "$here"/*/; do
  name=$(basename "$d")
  [ "$name" = "_lib" ] && continue
  [ -f "$d/plugin.toml" ] || continue
  for lib in lumin_channel lumin_memory lumin_rpc; do
    grep -q "import $lib" "$d"/*.py 2>/dev/null || continue
    cp "$here/_lib/$lib.py" "$d/$lib.py"
    echo "synced $name ($lib)"
  done
done
