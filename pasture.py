#!/usr/bin/env python3
# The pasture: every agent in Herdr as a cow in an ASCII meadow.
#
#   grazing in the meadow   working
#   lying down, chewing     idle
#   standing by the barn    done — finished and waiting for a look
#   stuck in the mud        blocked — needs your answer
#
# Opened by the herd plugin's pasture action (bound to prefix+m; see README.md).
# ←/→ (h/l, tab) pick a cow, enter or a click on the selected cow jumps to it,
# q or esc heads back to work.
#
# The sky runs on the laptop's clock, with that day's real sunrise and sunset for its
# time zone's city (Chicago on Central time). The sun crosses it by day; at night the
# stars come out, the moon shows tonight's actual phase, and idle cows fall asleep.
# Preview another time of day with --hour, e.g. `pasture.py --hour 22`.
import argparse
import curses
import functools
import json
import math
import os
import random
import re
import subprocess
import threading
import time
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone

from herdr_socket import openPopup

herdrBin = os.environ.get("HERDR_BIN_PATH") or "herdr"
TICK_SECONDS = 0.12
AGENT_POLL_SECONDS = 1.5
WORKSPACE_POLL_SECONDS = 10
SPRITE_WIDTH = 16
SPRITE_HEIGHT = 5
LABEL_ROWS = 3
CELL_WIDTH = 24
CELL_HEIGHT = 1 + SPRITE_HEIGHT + LABEL_ROWS + 1
STRIP_WIDTH = 26
SKY_HEIGHT = 5
MINIMUM_COLUMNS = STRIP_WIDTH * 2 + CELL_WIDTH
MINIMUM_ROWS = SKY_HEIGHT + CELL_HEIGHT + 4
GRAZING_SPEED = 2.5
TROTTING_SPEED = 45.0
WANDER_RANGE = 4
ZONE_TABLE_PATH = "/usr/share/zoneinfo/zone.tab"
# Greenwich: where the sun is reckoned from when the time zone has no city (e.g. UTC).
FALLBACK_COORDINATES = (51.4779, 0.0)
TWILIGHT_HOURS = 0.75
SYNODIC_MONTH_DAYS = 29.530588853
KNOWN_NEW_MOON = datetime(2000, 1, 6, 18, 14, tzinfo=timezone.utc)
TWINKLE_TICKS = 45

DEFAULT_STATE_LABELS = {
    "working": "grazing",
    "idle": "chewing the cud",
    "done": "back in the barn",
    "blocked": "stuck in the mud!",
    "unknown": "wandered off",
}
STATUS_PRIORITY = {"blocked": 0, "done": 1, "working": 2, "idle": 3, "unknown": 4}
COW_CHATTER = {
    "working": ["moo", "*munch munch*", "this grass is typed", "npm run graze", "git push --moo", "rebasing... moo", "mooving fast"],
    "idle": ["*chews cud*", "...", "moo?", "nice day for it", "any work for me?"],
    "done": ["moo! all done", "ready for review", "back in the barn", "udderly finished"],
    "blocked": ["MOO! help!", "I'm stuck!", "approve me pls", "MOOOO!"],
    "unknown": ["where am I?", "moo...?"],
}
NIGHT_CHATTER = {
    "working": ["moonlighting", "night shift moo", "*munches quietly*", "who needs sleep", "one more commit"],
    "idle": ["*snore*", "mmm... grass...", "five more minutes"],
    "done": ["moo! all done", "goodnight moo-n"],
}

# Sprites face left (head on the left); mirrorSprite turns them around.
STANDING = [
    "^__^            ",
    "(oo)\\_______    ",
    "(__)\\       )\\/\\",
    "    ||----w |   ",
    "    ||     ||   ",
]
WALKING = STANDING[:4] + ["    /\\     /\\   "]
GRAZING = [
    "                ",
    "^__^\\_______    ",
    "(oo)\\       )\\/\\",
    "(__)||----w |   ",
    "wWw ||     ||   ",
]
MUNCHING = GRAZING[:3] + ["(~~)||----w |   ", "wvw ||     ||   "]
LYING = [
    "                ",
    "                ",
    "^__^            ",
    "(oo)\\_______    ",
    "(__)(_______)~  ",
]
CHEWING = LYING[:4] + ["(~~)(_______)~  "]
SLEEPING = LYING[:3] + ["(--)\\_______    ", LYING[4]]
STUCK = [
    "                ",
    "^__^            ",
    "(OO)\\_______    ",
    "(__)\\       )\\/\\",
    "~~~~~~~~~~~~~~~~",
]
SINKING = STUCK[:2] + ["(oo)\\_______    ", STUCK[3], "~~-~~~-~~~~-~~-~"]
BARN = [
    "     _______      ",
    "    /       \\     ",
    "   /  BARN   \\    ",
    "  /___________\\   ",
    "  |  _______  |   ",
    "  | |\\     /| |   ",
    "  | | \\   / | |   ",
    "  | |  \\ /  | |   ",
    "  | |  / \\  | |   ",
    "  |_|_/___\\_|_|   ",
]
MUD_SIGN = [
    "  ___________ ",
    " |  THE MUD  |",
    " |___________|",
    "      | |     ",
]
SUN = [" \\ | / ", "-- O --", " / | \\ "]
CLOUD = ["   .--.    ", ".-(    ).  ", "(___.__)__)"]
MOON = [" ▄██▄ ", "██████", " ▀██▀ "]
MIRROR_TABLE = str.maketrans("()/\\[]{}<>", ")(\\/][}{><")
GRASS_CHARACTERS = ",'\"wv"
STAR_CHARACTERS = "..·+"

COLOR_ROLES = {
    "grass": (142, curses.COLOR_GREEN),
    "flower": (175, curses.COLOR_MAGENTA),
    "bloom": (214, curses.COLOR_YELLOW),
    "snore": (109, curses.COLOR_CYAN),
    "star": (229, curses.COLOR_WHITE),
    "moon": (229, curses.COLOR_YELLOW),
    "moonShadow": (239, curses.COLOR_BLACK),
    "window": (221, curses.COLOR_YELLOW),
    "sun": (214, curses.COLOR_YELLOW),
    "cloud": (250, curses.COLOR_WHITE),
    "fence": (137, curses.COLOR_YELLOW),
    "barn": (167, curses.COLOR_RED),
    "mud": (130, curses.COLOR_YELLOW),
    "cow": (230, curses.COLOR_WHITE),
    "title": (223, curses.COLOR_WHITE),
    "working": (142, curses.COLOR_GREEN),
    "idle": (246, curses.COLOR_WHITE),
    "done": (214, curses.COLOR_YELLOW),
    "blocked": (167, curses.COLOR_RED),
    "unknown": (175, curses.COLOR_MAGENTA),
}
# 256-colour overrides as the light changes. Status colours are left alone so a stuck
# cow reads the same at midnight as at noon.
PHASE_COLORS = {
    "dawn": {"cloud": 217, "sun": 215},
    "dusk": {"cloud": 175, "sun": 208},
    "night": {"grass": 65, "flower": 96, "bloom": 136, "cloud": 240, "fence": 95, "barn": 88, "mud": 94, "cow": 252},
}
colorPairs = {}


def mirrorSprite(sprite):
    return [eachRow[::-1].translate(MIRROR_TABLE) for eachRow in sprite]


def setupColors():
    if curses.has_colors():
        curses.start_color()
        curses.use_default_colors()


# Redefining the pairs recolours everything drawn with them, so the whole scene shifts at once.
def applyPalette(skyPhase):
    if not curses.has_colors():
        return
    hasExtendedPalette = curses.COLORS >= 256
    phaseColors = PHASE_COLORS.get(skyPhase, {})
    for pairNumber, (roleName, (extendedColor, basicColor)) in enumerate(COLOR_ROLES.items(), start=1):
        foregroundColor = phaseColors.get(roleName, extendedColor) if hasExtendedPalette else basicColor
        curses.init_pair(pairNumber, foregroundColor, -1)
        colorPairs[roleName] = curses.color_pair(pairNumber)


def colorFor(roleName):
    return colorPairs.get(roleName, curses.A_NORMAL)


def runHerdr(*arguments):
    try:
        completed = subprocess.run([herdrBin, *arguments], capture_output=True, text=True, timeout=3)
        return json.loads(completed.stdout) if completed.returncode == 0 else None
    except (OSError, ValueError, subprocess.TimeoutExpired):
        return None


# Polls Herdr off the render loop so the cows never stutter on a slow socket call.
class HerdWatcher(threading.Thread):
    def __init__(self):
        super().__init__(daemon=True)
        self.agents = None
        self.workspaceLabels = {}

    def run(self):
        lastWorkspacePoll = 0.0
        while True:
            agentResponse = runHerdr("agent", "list")
            if agentResponse:
                self.agents = agentResponse["result"]["agents"]
            if time.monotonic() - lastWorkspacePoll > WORKSPACE_POLL_SECONDS:
                workspaceResponse = runHerdr("workspace", "list")
                if workspaceResponse:
                    self.workspaceLabels = {
                        eachWorkspace["workspace_id"]: eachWorkspace.get("label") or eachWorkspace["workspace_id"]
                        for eachWorkspace in workspaceResponse["result"]["workspaces"]
                    }
                lastWorkspacePoll = time.monotonic()
            time.sleep(AGENT_POLL_SECONDS)


@dataclass
class Cow:
    paneId: str
    homeIndex: int
    positionX: float
    positionY: float
    name: str = ""
    status: str = "unknown"
    stateLabel: str = ""
    workspaceId: str = ""
    title: str = ""
    slotX: int = 0
    slotY: int = 0
    wanderOffset: int = 0
    restUntil: float = 0.0
    facingLeft: bool = True
    isMoving: bool = False
    speech: str = ""
    speechUntil: float = 0.0
    nextSpeechAt: float = field(default_factory=lambda: time.monotonic() + random.uniform(2, 8))


@dataclass
class Layout:
    rows: int
    columns: int
    meadowTop: int = 0
    meadowBottom: int = 0
    meadowCells: list = field(default_factory=list)
    barnYardSlots: list = field(default_factory=list)
    mudSlots: list = field(default_factory=list)
    grassTufts: list = field(default_factory=list)
    clouds: list = field(default_factory=list)
    stars: list = field(default_factory=list)

    @property
    def fitsHerd(self):
        return self.columns >= MINIMUM_COLUMNS and self.rows >= MINIMUM_ROWS


def buildLayout(rows, columns):
    layout = Layout(rows=rows, columns=columns)
    if not layout.fitsHerd:
        return layout
    layout.meadowTop = SKY_HEIGHT + 1
    # Two footer rows below the meadow: the selected cow's details and the key help.
    layout.meadowBottom = rows - 3
    meadowLeft = STRIP_WIDTH
    meadowWidth = columns - STRIP_WIDTH * 2
    meadowHeight = layout.meadowBottom - layout.meadowTop + 1
    layout.meadowCells = [
        (
            meadowLeft + cellColumn * CELL_WIDTH + (CELL_WIDTH - SPRITE_WIDTH) // 2,
            layout.meadowTop + cellRow * CELL_HEIGHT + 1,
        )
        for cellRow in range(max(meadowHeight // CELL_HEIGHT, 1))
        for cellColumn in range(max(meadowWidth // CELL_WIDTH, 1))
    ]
    # Shuffled with a fixed seed so the herd looks scattered but stays put between visits.
    random.Random(42).shuffle(layout.meadowCells)
    barnYardTop = layout.meadowTop + len(BARN) + 1
    layout.barnYardSlots = [
        (4, slotY) for slotY in range(barnYardTop, layout.meadowBottom - CELL_HEIGHT + 3, CELL_HEIGHT)
    ]
    mudTop = layout.meadowTop + len(MUD_SIGN) + 1
    layout.mudSlots = [
        (columns - STRIP_WIDTH + 4, slotY) for slotY in range(mudTop, layout.meadowBottom - CELL_HEIGHT + 3, CELL_HEIGHT)
    ]
    sceneryRandom = random.Random(7)
    scatteredTufts = [
        (
            sceneryRandom.randint(layout.meadowTop, layout.meadowBottom),
            sceneryRandom.randint(0, columns - 2),
            *sceneryRandom.choice(
                [(eachCharacter, "grass") for eachCharacter in GRASS_CHARACTERS] * 6 + [("*", "flower"), ("@", "bloom")]
            ),
        )
        for _ in range(columns * meadowHeight // 90)
    ]
    layout.grassTufts = [eachTuft for eachTuft in scatteredTufts if not isUnderLandmark(layout, eachTuft[0], eachTuft[1])]
    layout.clouds = [
        [sceneryRandom.uniform(0, columns), sceneryRandom.randint(1, SKY_HEIGHT - len(CLOUD)), sceneryRandom.uniform(0.4, 1.4)]
        for _ in range(max(columns // 60, 2))
    ]
    starRandom = random.Random(3)
    layout.stars = [
        (starRandom.randint(1, SKY_HEIGHT - 1), starRandom.randint(0, columns - 2), starRandom.choice(STAR_CHARACTERS), starRandom.randrange(TWINKLE_TICKS))
        for _ in range(columns * (SKY_HEIGHT - 1) // 30)
    ]
    return layout


def isUnderLandmark(layout, row, column):
    isUnderBarn = row < layout.meadowTop + len(BARN) and column < STRIP_WIDTH
    isUnderMudSign = row < layout.meadowTop + len(MUD_SIGN) and column >= layout.columns - STRIP_WIDTH
    isInPuddle = row >= layout.meadowBottom - 1 and column >= layout.columns - STRIP_WIDTH
    return isUnderBarn or isUnderMudSign or isInPuddle


def cowNameFor(agent):
    return agent.get("display_agent") or agent.get("name") or agent.get("agent") or "a cow"


def nextFreeHomeIndex(herd):
    takenIndexes = {eachCow.homeIndex for eachCow in herd.values()}
    return next(candidateIndex for candidateIndex in range(len(herd) + 1) if candidateIndex not in takenIndexes)


def syncHerd(herd, agents, layout, isFirstRoundup):
    livePaneIds = set()
    for currentAgent in agents:
        paneId = currentAgent["pane_id"]
        livePaneIds.add(paneId)
        cow = herd.get(paneId)
        if cow is None:
            homeIndex = nextFreeHomeIndex(herd)
            # Cows already out at pasture are just there; newcomers walk in from the right.
            cow = Cow(paneId=paneId, homeIndex=homeIndex, positionX=float(layout.columns), positionY=float(layout.meadowTop + 1))
            herd[paneId] = cow
        cow.name = cowNameFor(currentAgent)
        cow.status = currentAgent.get("agent_status") or "unknown"
        cow.stateLabel = (currentAgent.get("state_labels") or {}).get(cow.status) or DEFAULT_STATE_LABELS.get(cow.status, cow.status)
        cow.workspaceId = currentAgent.get("workspace_id") or ""
        cow.title = currentAgent.get("terminal_title_stripped") or ""
    for departedPaneId in set(herd) - livePaneIds:
        del herd[departedPaneId]
    assignSlots(herd, layout)
    if isFirstRoundup:
        for eachCow in herd.values():
            eachCow.positionX, eachCow.positionY = float(eachCow.slotX), float(eachCow.slotY)


def assignSlots(herd, layout):
    if not layout.fitsHerd:
        return
    slotsByPaneId = {}
    for regionStatus, regionSlots in (("done", layout.barnYardSlots), ("blocked", layout.mudSlots)):
        regionCows = sorted((eachCow for eachCow in herd.values() if eachCow.status == regionStatus), key=lambda eachCow: eachCow.homeIndex)
        slotsByPaneId.update({eachCow.paneId: eachSlot for eachCow, eachSlot in zip(regionCows, regionSlots)})
    for currentCow in herd.values():
        homeCell = layout.meadowCells[currentCow.homeIndex % len(layout.meadowCells)]
        currentCow.slotX, currentCow.slotY = slotsByPaneId.get(currentCow.paneId, homeCell)


def isAsleep(cow, isNight):
    return isNight and cow.status == "idle" and not cow.isMoving


def displayedStateLabel(cow, isNight):
    return "fast asleep" if isAsleep(cow, isNight) else cow.stateLabel


def moveCow(cow, now, elapsedSeconds, randomSource, isNight):
    if cow.status == "working" and not cow.isMoving and now >= cow.restUntil:
        cow.wanderOffset = randomSource.randint(-WANDER_RANGE, WANDER_RANGE)
        cow.restUntil = now + randomSource.uniform(2.5, 7)
    targetX = cow.slotX + (cow.wanderOffset if cow.status == "working" else 0)
    distanceX = targetX - cow.positionX
    distanceY = cow.slotY - cow.positionY
    isTrotting = abs(distanceX) > WANDER_RANGE * 2 or abs(distanceY) > 0.5
    stepSize = (TROTTING_SPEED if isTrotting else GRAZING_SPEED) * elapsedSeconds
    cow.positionX += max(-stepSize, min(stepSize, distanceX))
    cow.positionY += max(-stepSize / 2, min(stepSize / 2, distanceY))
    cow.isMoving = abs(distanceX) > 0.05 or abs(distanceY) > 0.05
    if abs(distanceX) > 0.05:
        cow.facingLeft = distanceX < 0
    elif cow.status in ("done", "blocked"):
        # Both edge strips face inward, toward the rest of the herd.
        cow.facingLeft = cow.status == "blocked"
    if now >= cow.nextSpeechAt:
        chatterChance = 1.0 if cow.status == "blocked" else 0.45
        if randomSource.random() < chatterChance:
            chatterLines = (NIGHT_CHATTER if isNight else COW_CHATTER).get(cow.status) or COW_CHATTER.get(cow.status, ["moo"])
            cow.speech = randomSource.choice(chatterLines)
            cow.speechUntil = now + 3
        cow.nextSpeechAt = now + randomSource.uniform(4, 12)


def spriteFor(cow, tick, isNight):
    isAlternateFrame = (tick // 4) % 2 == 1
    if cow.isMoving:
        sprite = WALKING if isAlternateFrame else STANDING
    elif cow.status == "working":
        sprite = MUNCHING if isAlternateFrame else GRAZING
    elif isAsleep(cow, isNight):
        sprite = SLEEPING
    elif cow.status == "idle":
        sprite = CHEWING if (tick // 7) % 2 == 1 else LYING
    elif cow.status == "blocked":
        sprite = SINKING if isAlternateFrame else STUCK
    else:
        sprite = STANDING
    return sprite if cow.facingLeft else mirrorSprite(sprite)


def putText(screen, row, column, text, attributes=curses.A_NORMAL):
    rows, columns = screen.getmaxyx()
    if not 0 <= row < rows or column >= columns:
        return
    if column < 0:
        text = text[-column:]
        column = 0
    # curses refuses to write the bottom-right cell, so leave the last column alone.
    visibleText = text[: columns - column - 1]
    if visibleText:
        try:
            screen.addstr(row, column, visibleText, attributes)
        except curses.error:
            pass


# Spaces inside a row's outline are drawn so grass doesn't show through the cow;
# spaces outside it stay transparent so the meadow wraps around the shape.
def putSprite(screen, top, left, sprite, roleForCharacter):
    for rowOffset, spriteRow in enumerate(sprite):
        outlineStart = len(spriteRow) - len(spriteRow.lstrip())
        outlineEnd = len(spriteRow.rstrip())
        for columnOffset in range(outlineStart, outlineEnd):
            spriteCharacter = spriteRow[columnOffset]
            putText(screen, top + rowOffset, left + columnOffset, spriteCharacter, colorFor(roleForCharacter(rowOffset, spriteCharacter)))


@dataclass
class Sky:
    hour: float
    sunriseHour: float
    sunsetHour: float

    @property
    def phase(self):
        if abs(self.hour - self.sunriseHour) < TWILIGHT_HOURS:
            return "dawn"
        if abs(self.hour - self.sunsetHour) < TWILIGHT_HOURS:
            return "dusk"
        return "day" if self.sunriseHour < self.hour < self.sunsetHour else "night"


def toHourOfDay(moment):
    return moment.hour + moment.minute / 60 + moment.second / 3600


def localZoneName():
    configuredZone = os.environ.get("TZ", "").lstrip(":")
    return configuredZone or os.path.realpath("/etc/localtime").partition("zoneinfo/")[2]


# ISO 6709 as the tz database writes it: ±DDMM[SS] latitude, ±DDDMM[SS] longitude.
def parseZoneCoordinate(isoCoordinate, degreeDigits):
    digits = isoCoordinate[1:]
    degrees = int(digits[:degreeDigits]) + int(digits[degreeDigits : degreeDigits + 2]) / 60 + int(digits[degreeDigits + 2 :] or 0) / 3600
    return -degrees if isoCoordinate[0] == "-" else degrees


# The laptop only knows its time zone, so the sun is reckoned from that zone's reference
# city in the tz database (America/Chicago is Chicago): within a few minutes nearby.
@functools.cache
def skyCoordinates():
    zoneName = localZoneName()
    try:
        with open(ZONE_TABLE_PATH) as zoneTable:
            for eachLine in zoneTable:
                zoneColumns = eachLine.rstrip("\n").split("\t")
                coordinateMatch = len(zoneColumns) >= 3 and re.fullmatch(r"([+-]\d+)([+-]\d+)", zoneColumns[1])
                if coordinateMatch and zoneColumns[2] == zoneName:
                    return parseZoneCoordinate(coordinateMatch[1], 2), parseZoneCoordinate(coordinateMatch[2], 3)
    except OSError:
        pass
    return FALLBACK_COORDINATES


# NOAA's sunrise equation, good to a minute or two. 90.833° rather than 90° counts the
# sun as up once its top edge clears the horizon, refraction included.
def sunTimes(localDate):
    latitudeDegrees, longitudeDegrees = skyCoordinates()
    fractionalYear = 2 * math.pi / 365 * (localDate.timetuple().tm_yday - 1)
    equationOfTimeMinutes = 229.18 * (
        0.000075 + 0.001868 * math.cos(fractionalYear) - 0.032077 * math.sin(fractionalYear)
        - 0.014615 * math.cos(2 * fractionalYear) - 0.040849 * math.sin(2 * fractionalYear)
    )
    solarDeclination = (
        0.006918 - 0.399912 * math.cos(fractionalYear) + 0.070257 * math.sin(fractionalYear)
        - 0.006758 * math.cos(2 * fractionalYear) + 0.000907 * math.sin(2 * fractionalYear)
        - 0.002697 * math.cos(3 * fractionalYear) + 0.00148 * math.sin(3 * fractionalYear)
    )
    latitude = math.radians(latitudeDegrees)
    hourAngleCosine = (
        math.cos(math.radians(90.833)) / (math.cos(latitude) * math.cos(solarDeclination))
        - math.tan(latitude) * math.tan(solarDeclination)
    )
    # Clamped so a polar time zone gets endless day or night instead of a math error.
    hourAngleDegrees = math.degrees(math.acos(min(max(hourAngleCosine, -1.0), 1.0)))
    utcMidnight = datetime(localDate.year, localDate.month, localDate.day, tzinfo=timezone.utc)
    sunriseUtcMinutes = 720 - 4 * (longitudeDegrees + hourAngleDegrees) - equationOfTimeMinutes
    sunsetUtcMinutes = 720 - 4 * (longitudeDegrees - hourAngleDegrees) - equationOfTimeMinutes
    return tuple(
        toHourOfDay((utcMidnight + timedelta(minutes=eachUtcMinutes)).astimezone())
        for eachUtcMinutes in (sunriseUtcMinutes, sunsetUtcMinutes)
    )


def readSky(forcedHour):
    localNow = datetime.now().astimezone()
    return Sky(toHourOfDay(localNow) if forcedHour is None else forcedHour, *sunTimes(localNow.date()))


# 0 is a new moon, 0.5 full.
def moonPhase():
    daysSinceNewMoon = (datetime.now(timezone.utc) - KNOWN_NEW_MOON).total_seconds() / 86400
    return daysSinceNewMoon / SYNODIC_MONTH_DAYS % 1


# East (left) to west (right), low at both ends so it rises from and sets behind the fence.
def arcPosition(layout, arcProgress, spriteWidth):
    row = 1 + round((SKY_HEIGHT - 3) * (1 - math.sin(math.pi * arcProgress)))
    column = round(2 + arcProgress * (layout.columns - spriteWidth - 4))
    return row, column


# A cell is lit when it's past the terminator, a half-ellipse whose width swings with
# the phase: the right side fills in while waxing, then the left side empties out.
def drawMoon(screen, top, left, lunarPhase):
    terminatorWidth = math.cos(2 * math.pi * lunarPhase)
    for rowOffset, moonRow in enumerate(MOON):
        discY = (rowOffset + 0.5) / len(MOON) * 2 - 1
        rowHalfWidth = math.sqrt(1 - discY * discY)
        for columnOffset, moonCharacter in enumerate(moonRow):
            if moonCharacter == " ":
                # Blank corners still cover the stars, or one reads as part of the moon.
                putText(screen, top + rowOffset, left + columnOffset, " ")
                continue
            discX = (columnOffset + 0.5) / len(moonRow) * 2 - 1
            isLit = discX > rowHalfWidth * terminatorWidth if lunarPhase < 0.5 else discX < -rowHalfWidth * terminatorWidth
            putText(screen, top + rowOffset, left + columnOffset, moonCharacter, colorFor("moon" if isLit else "moonShadow"))


def drawSky(screen, layout, tick, sky):
    if sky.phase != "day":
        # Twilight only shows a few of them.
        visibleStars = layout.stars if sky.phase == "night" else layout.stars[::3]
        for starRow, starColumn, starCharacter, twinkleOffset in visibleStars:
            isTwinkling = (tick + twinkleOffset) % TWINKLE_TICKS < 3
            starAttributes = colorFor("star") | (curses.A_BOLD if isTwinkling else curses.A_DIM)
            putText(screen, starRow, starColumn, "*" if isTwinkling else starCharacter, starAttributes)
    sunProgress = (sky.hour - sky.sunriseHour) / (sky.sunsetHour - sky.sunriseHour)
    if 0 <= sunProgress <= 1:
        putSprite(screen, *arcPosition(layout, sunProgress, len(SUN[0])), SUN, lambda *_: "sun")
    moonProgress = (sky.hour - sky.sunsetHour) % 24 / (24 - sky.sunsetHour + sky.sunriseHour)
    if moonProgress <= 1:
        drawMoon(screen, *arcPosition(layout, moonProgress, len(MOON[0])), moonPhase())


def drawScenery(screen, layout, tick, sky):
    drawSky(screen, layout, tick, sky)
    for cloud in layout.clouds:
        cloud[0] += cloud[2] * TICK_SECONDS
        if cloud[0] > layout.columns:
            cloud[0] = -len(CLOUD[0])
        putSprite(screen, cloud[1], int(cloud[0]), CLOUD, lambda *_: "cloud")
    fence = ("--+" * (layout.columns // 3 + 1))[: layout.columns]
    putText(screen, SKY_HEIGHT, 0, fence, colorFor("fence"))
    for tuftRow, tuftColumn, tuftCharacter, tuftRole in layout.grassTufts:
        putText(screen, tuftRow, tuftColumn, tuftCharacter, colorFor(tuftRole))
    # The hayloft lights up after dark.
    isHayloftLit = sky.phase == "night"
    putSprite(screen, layout.meadowTop, 2, BARN, lambda _, barnCharacter: "window" if isHayloftLit and barnCharacter.isalpha() else "barn")
    mudLeft = layout.columns - STRIP_WIDTH + 4
    putSprite(screen, layout.meadowTop, mudLeft, MUD_SIGN, lambda *_: "fence")
    puddleWave = "~-~~" if (tick // 10) % 2 else "~~-~"
    for puddleRow in (layout.meadowBottom - 1, layout.meadowBottom):
        putText(screen, puddleRow, mudLeft - 2, (puddleWave * 6)[: STRIP_WIDTH - 3], colorFor("mud"))


def drawTitle(screen, layout, herd, isNight):
    statusCounts = {}
    for eachCow in herd.values():
        statusCounts[eachCow.status] = statusCounts.get(eachCow.status, 0) + 1
    censusParts = [
        f"{statusCounts[eachStatus]} {'fast asleep' if isNight and eachStatus == 'idle' else DEFAULT_STATE_LABELS[eachStatus]}"
        for eachStatus in ("working", "idle", "done", "blocked", "unknown")
        if statusCounts.get(eachStatus)
    ]
    herdSize = f"{len(herd)} cow{'s' if len(herd) != 1 else ''}"
    putText(screen, 0, 1, f" THE PASTURE  ·  {herdSize}  ·  " + "  ·  ".join(censusParts), colorFor("title") | curses.A_BOLD)


def drawCow(screen, cow, isSelected, tick, now, workspaceLabels, isNight):
    left, top = round(cow.positionX), round(cow.positionY)
    sprite = spriteFor(cow, tick, isNight)

    def roleForCharacter(rowOffset, spriteCharacter):
        if rowOffset == SPRITE_HEIGHT - 1 and cow.status == "blocked" and not cow.isMoving and spriteCharacter in "~-":
            return "mud"
        if rowOffset == SPRITE_HEIGHT - 1 and spriteCharacter in "wWv" and not cow.isMoving and cow.status == "working":
            return "grass"
        return "cow"

    putSprite(screen, top, left, sprite, roleForCharacter)
    headColumn = left if cow.facingLeft else left + SPRITE_WIDTH - 4
    if cow.status == "blocked" and not cow.isMoving and (tick // 3) % 2 == 0:
        putText(screen, top - 1, headColumn + 1, "!!", colorFor("blocked") | curses.A_BOLD)
    elif cow.status == "unknown":
        putText(screen, top - 1, headColumn + 1, "?", colorFor("unknown") | curses.A_BOLD)
    elif isAsleep(cow, isNight):
        putText(screen, top + 1, headColumn + 3, "zZz"[: (tick // 5) % 4], colorFor("snore") | curses.A_BOLD)
    if cow.speech and now < cow.speechUntil:
        speechBubble = f"( {cow.speech} )"
        bubbleColumn = headColumn + 3 if cow.facingLeft else headColumn + 1 - len(speechBubble)
        speechRole = "blocked" if cow.status == "blocked" else "title"
        putText(screen, top - 1, bubbleColumn, speechBubble, colorFor(speechRole))
    centerColumn = left + SPRITE_WIDTH // 2
    nameAttributes = curses.A_BOLD | (curses.A_REVERSE | colorFor(cow.status) if isSelected else colorFor("title"))
    labelLines = [
        (cow.name, nameAttributes),
        (displayedStateLabel(cow, isNight), colorFor(cow.status)),
        (workspaceLabels.get(cow.workspaceId, cow.workspaceId), curses.A_DIM),
    ]
    for lineOffset, (labelText, labelAttributes) in enumerate(labelLines):
        # Padded so neighbouring grass can't run into the words.
        clippedText = f" {labelText[: CELL_WIDTH - 4]} "
        putText(screen, top + SPRITE_HEIGHT + lineOffset, centerColumn - len(clippedText) // 2, clippedText, labelAttributes)


def drawFooter(screen, layout, selectedCow, workspaceLabels, isNight):
    if selectedCow:
        detailParts = [selectedCow.name, displayedStateLabel(selectedCow, isNight), workspaceLabels.get(selectedCow.workspaceId, selectedCow.workspaceId), selectedCow.title]
        putText(screen, layout.rows - 2, 1, "  ·  ".join(eachPart for eachPart in detailParts if eachPart), colorFor(selectedCow.status) | curses.A_BOLD)
    putText(screen, layout.rows - 1, 1, "←/→ pick a cow   enter go to cow   q back to work", curses.A_DIM)


def orderHerd(herd):
    return sorted(herd.values(), key=lambda eachCow: (STATUS_PRIORITY.get(eachCow.status, 9), eachCow.name))


def cowAt(herd, clickRow, clickColumn):
    return next(
        (
            eachCow
            for eachCow in herd.values()
            if round(eachCow.positionY) - 1 <= clickRow < round(eachCow.positionY) + SPRITE_HEIGHT + LABEL_ROWS
            and round(eachCow.positionX) <= clickColumn < round(eachCow.positionX) + SPRITE_WIDTH
        ),
        None,
    )


def runPasture(screen, forcedHour):
    curses.curs_set(0)
    screen.timeout(int(TICK_SECONDS * 1000))
    curses.mousemask(curses.ALL_MOUSE_EVENTS)
    setupColors()
    watcher = HerdWatcher()
    watcher.start()
    randomSource = random.Random()
    herd = {}
    layout = buildLayout(*screen.getmaxyx())
    selectedPaneId = None
    hasRoundedUp = False
    tick = 0
    lastFrameAt = time.monotonic()
    paintedPhase = None
    while True:
        now = time.monotonic()
        elapsedSeconds, lastFrameAt = now - lastFrameAt, now
        sky = readSky(forcedHour)
        if sky.phase != paintedPhase:
            applyPalette(sky.phase)
            paintedPhase = sky.phase
        isNight = sky.phase == "night"
        if watcher.agents is not None:
            syncHerd(herd, watcher.agents, layout, isFirstRoundup=not hasRoundedUp)
            hasRoundedUp = True
        orderedCows = orderHerd(herd)
        if selectedPaneId not in herd:
            selectedPaneId = orderedCows[0].paneId if orderedCows else None

        screen.erase()
        if not layout.fitsHerd:
            putText(screen, 0, 0, f"the herd needs more room: at least {MINIMUM_COLUMNS}x{MINIMUM_ROWS} (q to leave)")
        elif not hasRoundedUp:
            putText(screen, layout.rows // 2, layout.columns // 2 - 12, "rounding up the herd...", colorFor("title"))
        else:
            drawScenery(screen, layout, tick, sky)
            drawTitle(screen, layout, herd, isNight)
            if not herd:
                putText(screen, layout.rows // 2, layout.columns // 2 - 15, "the pasture is empty. no cows yet", colorFor("title"))
            for currentCow in sorted(herd.values(), key=lambda eachCow: eachCow.positionY):
                moveCow(currentCow, now, elapsedSeconds, randomSource, isNight)
                drawCow(screen, currentCow, currentCow.paneId == selectedPaneId, tick, now, watcher.workspaceLabels, isNight)
            drawFooter(screen, layout, herd.get(selectedPaneId), watcher.workspaceLabels, isNight)
        screen.refresh()

        pressedKey = screen.getch()
        if pressedKey in (ord("q"), 27):
            return None
        if pressedKey == curses.KEY_RESIZE:
            layout = buildLayout(*screen.getmaxyx())
            assignSlots(herd, layout)
        elif pressedKey in (curses.KEY_ENTER, 10, 13, ord(" ")) and selectedPaneId:
            return selectedPaneId
        elif pressedKey == curses.KEY_MOUSE:
            try:
                _, clickColumn, clickRow, _, _ = curses.getmouse()
            except curses.error:
                continue
            clickedCow = cowAt(herd, clickRow, clickColumn)
            if clickedCow and clickedCow.paneId == selectedPaneId:
                return selectedPaneId
            if clickedCow:
                selectedPaneId = clickedCow.paneId
        elif orderedCows and pressedKey in (curses.KEY_RIGHT, curses.KEY_DOWN, ord("l"), ord("j"), ord("\t")):
            selectedIndex = [eachCow.paneId for eachCow in orderedCows].index(selectedPaneId)
            selectedPaneId = orderedCows[(selectedIndex + 1) % len(orderedCows)].paneId
        elif orderedCows and pressedKey in (curses.KEY_LEFT, curses.KEY_UP, ord("h"), ord("k"), curses.KEY_BTAB):
            selectedIndex = [eachCow.paneId for eachCow in orderedCows].index(selectedPaneId)
            selectedPaneId = orderedCows[(selectedIndex - 1) % len(orderedCows)].paneId
        tick += 1


if __name__ == "__main__":
    argumentParser = argparse.ArgumentParser(description="Every Herdr agent as a cow in an ASCII meadow.")
    argumentParser.add_argument("--hour", type=float, help="pretend it's this hour (0-24) to preview the sky, e.g. 22 for night")
    argumentParser.add_argument("--open", action="store_true", help="ask Herdr to open the pasture as the herd plugin's popup")
    arguments = argumentParser.parse_args()
    if arguments.open:
        openPopup("pasture")
        raise SystemExit
    # Without this, curses waits a full second to decide whether esc starts an arrow key.
    os.environ.setdefault("ESCDELAY", "25")
    try:
        chosenPaneId = curses.wrapper(runPasture, arguments.hour)
    except KeyboardInterrupt:
        chosenPaneId = None
    if chosenPaneId:
        subprocess.run([herdrBin, "agent", "focus", chosenPaneId], capture_output=True, timeout=3)
