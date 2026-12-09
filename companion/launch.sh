#!/bin/sh
# A Proton process cannot set the Linux executable bit through the Windows API.
# The MCP config supplies the native binary's absolute path as a literal argument.
set -eu
binary=$1
shift
if [ ! -x "$binary" ]; then
    chmod u+x -- "$binary"
fi
exec "$binary" --headless --no-header -- "$@"
