#!/usr/bin/env python3
# One-line herd census for the right edge of the tab bar (tab_bar_right in config.toml):
#
#   🐄 10  🌱 2  🏠 1  🌾 6  🆘 claude-1's stuck in the mud!
#
# grazing = working, barn = done, cud = idle. A stuck cow is named outright,
# since that's the one waiting on you.
import json
import os
import subprocess

CENSUS_SYMBOLS = [("working", "🌱"), ("done", "🏠"), ("idle", "🌾"), ("unknown", "❓")]
herdrBin = os.environ.get("HERDR_BIN_PATH") or "herdr"


def cowName(agent):
    return agent.get("display_agent") or agent.get("name") or agent.get("agent") or "a cow"


def describeStuckCows(stuckNames):
    if len(stuckNames) == 1:
        return f"🆘 {stuckNames[0]}'s stuck in the mud!"
    if len(stuckNames) == 2:
        return f"🆘 {stuckNames[0]} & {stuckNames[1]} are stuck in the mud!"
    return f"🆘 {len(stuckNames)} cows stuck in the mud!"


completed = subprocess.run([herdrBin, "agent", "list"], capture_output=True, text=True, timeout=2, check=True)
agents = json.loads(completed.stdout)["result"]["agents"]

if not agents:
    print("🐄 the pasture is empty")
else:
    statusCounts = {}
    for currentAgent in agents:
        currentStatus = currentAgent.get("agent_status", "unknown")
        statusCounts[currentStatus] = statusCounts.get(currentStatus, 0) + 1
    censusParts = [f"🐄 {len(agents)}"] + [
        f"{eachSymbol} {statusCounts[eachStatus]}" for eachStatus, eachSymbol in CENSUS_SYMBOLS if statusCounts.get(eachStatus)
    ]
    stuckNames = [cowName(eachAgent) for eachAgent in agents if eachAgent.get("agent_status") == "blocked"]
    if stuckNames:
        censusParts.append(describeStuckCows(stuckNames))
    print("  ".join(censusParts))
