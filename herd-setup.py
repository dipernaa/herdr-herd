#!/usr/bin/env python3
# Points <plugin config dir>/current (~/.config/herdr/plugins/config/herd/current) at
# this plugin. A GitHub install lives in a hashed checkout that moves on every update,
# while config.toml needs fixed paths for the moo, the cowbell, and the tab-bar census.
#
# Herdr runs this on every server start (the startup hook). Run it yourself, as the
# "setup" action, right after `herdr plugin install`, `link`, or `update`.
import os

pluginRoot = os.environ.get("HERDR_PLUGIN_ROOT") or os.path.dirname(os.path.abspath(__file__))
configDirectory = os.environ.get("HERDR_PLUGIN_CONFIG_DIR") or os.path.expanduser("~/.config/herdr/plugins/config/herd")
linkPath = os.path.join(configDirectory, "current")

if os.path.realpath(linkPath) != os.path.realpath(pluginRoot):
    os.makedirs(configDirectory, exist_ok=True)
    # Swapping in a fresh link with a rename means config.toml never sees a missing path.
    stagingPath = f"{linkPath}.new"
    if os.path.lexists(stagingPath):
        os.remove(stagingPath)
    os.symlink(pluginRoot, stagingPath)
    os.replace(stagingPath, linkPath)

print(f"the herd is home: {linkPath} -> {pluginRoot}")
