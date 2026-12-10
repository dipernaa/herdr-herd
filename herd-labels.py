#!/usr/bin/env python3
# Pastoral status text for every agent, under its real name (claude-1 stays
# claude-1): "grazing" while working, "chewing the cud" when idle, and so on.
#
#   (no arguments)  the herd plugin's hook for pane.agent_status_changed: labels the
#                   pane if it isn't labelled yet, so new and restored agents pick the
#                   labels up on their first status change
#   --roundup       label every live agent now
#
# Presentation only: Herdr's waits, notifications, and sounds still see the real states.
import json
import os
import subprocess
import sys

METADATA_SOURCE = "user:herd"
PASTURE_STATE_LABELS = {
    "working": "grazing",
    "idle": "chewing the cud",
    "done": "back in the barn",
    "blocked": "stuck in the mud!",
    "unknown": "wandered off",
}
herdrBin = os.environ.get("HERDR_BIN_PATH") or "herdr"


def labelPane(paneId, agentKind):
    stateLabelArguments = [
        argument
        for eachState, eachLabel in PASTURE_STATE_LABELS.items()
        for argument in ("--state-label", f"{eachState}={eachLabel}")
    ]
    # Clearing the display agent also retires the cow names this source used to hand out.
    subprocess.run(
        [herdrBin, "pane", "report-metadata", paneId, "--source", METADATA_SOURCE, "--agent", agentKind, "--clear-display-agent", *stateLabelArguments],
        capture_output=True,
        timeout=3,
    )


def labelChangedPane():
    statusChange = json.loads(os.environ.get("HERDR_PLUGIN_EVENT_JSON") or "{}").get("data") or {}
    if statusChange.get("state_labels") == PASTURE_STATE_LABELS or not statusChange.get("agent"):
        return
    labelPane(statusChange["pane_id"], statusChange["agent"])


def roundUpHerd():
    completed = subprocess.run([herdrBin, "agent", "list"], capture_output=True, text=True, timeout=3, check=True)
    for currentAgent in json.loads(completed.stdout)["result"]["agents"]:
        labelPane(currentAgent["pane_id"], currentAgent.get("agent") or "claude")
        print(f"{currentAgent['pane_id']:>8}  {currentAgent.get('name') or currentAgent.get('agent')}")


if __name__ == "__main__":
    if "--roundup" in sys.argv:
        roundUpHerd()
    else:
        try:
            labelChangedPane()
        except (OSError, ValueError, subprocess.TimeoutExpired):
            # Runs on every status change; a failure here must never be louder than a missing label.
            pass
