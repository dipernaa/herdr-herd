#!/usr/bin/env python3
# When pigs fly? When cows do. Herdr moos when an agent finishes in a background
# workspace; at that same moment there's a 1-in-250 chance a cow flaps across the screen.
#
#   event   the herd plugin's hook for pane.agent_status_changed: roll the dice
#   launch  open the flight popup right now (the plugin's "fly" action, for a preview)
#   fly     the popup itself: one pass across the screen, then it closes
#
# Wired up by herdr-plugin.toml.
import json
import math
import os
import random
import select
import shutil
import sys
import termios
import time
import tty

from herdr_socket import callHerdr, openPopup

FLIGHT_CHANCE = 1 / 250
FLIGHT_SECONDS = 2.6
FRAME_SECONDS = 1 / 30
WINGBEAT_SECONDS = 0.15
POPUP_HEIGHT = 11

# Head on the left: she flies right to left, wings on her back, legs trailing.
WINGS_UP = [
    r"      \\    //   ",
    r"       \\  //    ",
    r"^__^    \\//     ",
]
WINGS_OUT = [
    r"                 ",
    r"                 ",
    r"^__^ ___\\//___  ",
]
BODY = [
    r"(oo)\_______     ",
    r"(__)\       )\/\ ",
    r"    ||----w |    ",
    r"    \\     \\    ",
]
SPRITE_WIDTH = len(BODY[0])
WING_ROWS = len(WINGS_UP)
TRAIL = "  ~ ~~  ~~~   ~~"
SPEECH = "(MOOO!) "
COLORS = {"cow": "\x1b[38;5;230m", "wing": "\x1b[1;38;5;255m", "trail": "\x1b[38;5;245m", "speech": "\x1b[1;38;5;214m"}
RESET = "\x1b[0m"


def findFocused(items):
    return next((eachItem for eachItem in items if eachItem.get("focused")), None)


def findFocusedWorkspaceId():
    focusedWorkspace = findFocused(callHerdr("workspace.list", {}).get("workspaces", []))
    return focusedWorkspace["workspace_id"] if focusedWorkspace else None


# The popup swallows every keystroke while it's up, so the flight hands them on to the
# pane you were typing in.
def findFocusedPaneId():
    workspaceId = findFocusedWorkspaceId()
    focusedTab = findFocused(callHerdr("tab.list", {"workspace_id": workspaceId}).get("tabs", []))
    if not focusedTab:
        return None
    tabPanes = [eachPane for eachPane in callHerdr("pane.list", {"workspace_id": workspaceId}).get("panes", []) if eachPane.get("tab_id") == focusedTab["tab_id"]]
    focusedPane = findFocused(tabPanes)
    return focusedPane["pane_id"] if focusedPane else None


def launchFlight():
    openPopup("flying-cow", width="100%", height=POPUP_HEIGHT, env={"HERD_FORWARD_PANE": findFocusedPaneId() or ""})


def handleAgentEvent():
    statusChange = json.loads(os.environ.get("HERDR_PLUGIN_EVENT_JSON") or "{}").get("data") or {}
    if statusChange.get("agent_status") != "done" or random.random() >= FLIGHT_CHANCE:
        return
    # Herdr only moos for background workspaces, so the cow only flies then too.
    if statusChange.get("workspace_id") == findFocusedWorkspaceId():
        return
    launchFlight()


def roleAt(spriteRow, spriteColumn):
    return "wing" if spriteRow < WING_ROWS and spriteColumn >= 5 else "cow"


def renderFrame(columns, rows, elapsedSeconds):
    cells = [[(" ", None)] * columns for _ in range(rows)]

    def paint(row, column, text, role):
        for offset, eachCharacter in enumerate(text):
            if 0 <= row < rows and 0 <= column + offset < columns and eachCharacter != " ":
                cells[row][column + offset] = (eachCharacter, role)

    progress = elapsedSeconds / FLIGHT_SECONDS
    left = round(columns - progress * (columns + SPRITE_WIDTH + len(TRAIL)))
    bob = round(math.sin(elapsedSeconds * 2 * math.pi * 1.3))
    top = max((rows - WING_ROWS - len(BODY)) // 2 + bob, 0)
    wings = WINGS_UP if int(elapsedSeconds / WINGBEAT_SECONDS) % 2 == 0 else WINGS_OUT
    for spriteRow, spriteLine in enumerate(wings + BODY):
        for spriteColumn, spriteCharacter in enumerate(spriteLine):
            paint(top + spriteRow, left + spriteColumn, spriteCharacter, roleAt(spriteRow, spriteColumn))
    trailShift = int(elapsedSeconds / WINGBEAT_SECONDS) % 3
    for trailRow in (top + WING_ROWS, top + WING_ROWS + 1):
        paint(trailRow, left + SPRITE_WIDTH, TRAIL[trailShift:], "trail")
    if 0.25 < progress < 0.75:
        paint(top + WING_ROWS - 1, left - len(SPEECH), SPEECH, "speech")

    # Skipping the last column keeps the terminal from scrolling when the final row fills.
    frameParts = []
    for rowIndex, rowCells in enumerate(cells):
        frameParts.append(f"\x1b[{rowIndex + 1};1H")
        currentRole = None
        for eachCharacter, eachRole in rowCells[: columns - 1]:
            if eachRole != currentRole:
                frameParts.append(COLORS.get(eachRole, RESET) if eachRole else RESET)
                currentRole = eachRole
            frameParts.append(eachCharacter)
        frameParts.append(RESET)
    return "".join(frameParts)


def flyAcross():
    forwardPaneId = os.environ.get("HERD_FORWARD_PANE")
    columns, rows = shutil.get_terminal_size()
    stdinDescriptor = sys.stdin.fileno()
    savedTerminal = termios.tcgetattr(stdinDescriptor)
    tty.setraw(stdinDescriptor)
    sys.stdout.write("\x1b[?25l")
    try:
        startedAt = time.monotonic()
        while (elapsedSeconds := time.monotonic() - startedAt) < FLIGHT_SECONDS:
            sys.stdout.write(renderFrame(columns, rows, elapsedSeconds))
            sys.stdout.flush()
            readable, _, _ = select.select([stdinDescriptor], [], [], FRAME_SECONDS)
            if readable:
                typedBytes = os.read(stdinDescriptor, 4096)
                if forwardPaneId:
                    callHerdr("pane.send_text", {"pane_id": forwardPaneId, "text": typedBytes.decode(errors="ignore")})
    finally:
        termios.tcsetattr(stdinDescriptor, termios.TCSADRAIN, savedTerminal)
        sys.stdout.write("\x1b[?25h" + RESET)
        sys.stdout.flush()


if __name__ == "__main__":
    mode = sys.argv[1] if len(sys.argv) > 1 else "event"
    try:
        {"event": handleAgentEvent, "launch": launchFlight, "fly": flyAcross}[mode]()
    except (OSError, ValueError, RuntimeError):
        # A hook that fails loudly on every status change would be far worse than a cow that
        # stays home (herdr answers ui_busy while another popup is open, for one).
        if mode != "event":
            raise
