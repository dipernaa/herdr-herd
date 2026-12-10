#!/usr/bin/env python3
# Synthesizes the herd's notification sounds from scratch (no samples, no licenses):
#
#   moo-*.mp3    synthetic moos, one per voice in MOO_VOICES (retired: done now plays a real cow, moo.mp3)
#   cowbell.mp3  a cow is stuck in the mud (needs input) — 808-style, because more cowbell
#
# Re-run after tweaking: python3 make-sounds.py   (needs `lame` on PATH)
import math
import os
import random
import struct
import subprocess
import tempfile
import wave

SAMPLE_RATE = 44100
soundsDirectory = os.path.dirname(os.path.abspath(__file__))


def smoothstep(edgeStart, edgeEnd, position):
    progress = min(max((position - edgeStart) / (edgeEnd - edgeStart), 0.0), 1.0)
    return progress * progress * (3 - 2 * progress)


# Three cows to audition; config.toml's done_path picks the winner.
#   bessie  the classic barnyard moo
#   angus   a deep, gravelly bull
#   daisy   a short, high calf
MOO_VOICES = {
    "bessie": {"baseHz": 112, "swellHz": 38, "sagHz": 28, "durationSeconds": 1.15, "roughness": 0.3},
    "angus": {"baseHz": 78, "swellHz": 26, "sagHz": 18, "durationSeconds": 1.35, "roughness": 0.45},
    "daisy": {"baseHz": 165, "swellHz": 55, "sagHz": 40, "durationSeconds": 0.7, "roughness": 0.18},
}
FORMANT_UPDATE_SAMPLES = 64
# Peak-normalized like the bell, a sustained moo lands ~8 dB louder than a brief clang.
MOO_PEAK_LEVEL = 0.33
BREATH_LEVEL = 0.25


# A smooth sine stack with slow vibrato and echo sounds like a ghost. Flutter in the
# 20-80 Hz range (a subharmonic at half the pitch, fast wobble in pitch or loudness)
# sounds like the other end of the cow. What's left: a buzzy, steady voice that opens
# from a short nasal "mmm" into a wide "AWW", roughness as cycle-to-cycle jitter, and
# a little breath.
def synthesizeMoo(baseHz, swellHz, sagHz, durationSeconds, roughness):
    randomSource = random.Random(11)
    totalSamples = int(durationSeconds * SAMPLE_RATE)
    harmonicCount = int(4500 / baseHz)
    harmonicWeights = [0.0] * (harmonicCount + 1)
    breathNoise = bandpass([randomSource.uniform(-1, 1) for _ in range(totalSamples)], 1800, 0.7)
    samples = []
    phase = 0.0
    pitchDrift = 0.0
    cycleJitter = 0.0
    openness = 0.0
    for sampleIndex in range(totalSamples):
        progress = sampleIndex / totalSamples
        pitchDrift = 0.9995 * pitchDrift + 0.0005 * randomSource.uniform(-1, 1)
        fundamentalHz = (
            baseHz + swellHz * smoothstep(0.05, 0.3, progress) - sagHz * smoothstep(0.55, 1.0, progress)
        ) * (1 + pitchDrift + cycleJitter)
        phase += 2 * math.pi * fundamentalHz / SAMPLE_RATE
        if phase >= 2 * math.pi:
            phase -= 2 * math.pi
            cycleJitter = 0.01 * roughness * randomSource.uniform(-1, 1)
        if sampleIndex % FORMANT_UPDATE_SAMPLES == 0:
            # "mmm" (mouth shut, nasal) → "AWW" (wide open) → closing toward "ooh" at the end.
            openness = smoothstep(0.03, 0.25, progress) - 0.4 * smoothstep(0.7, 1.0, progress)
            firstFormantHz = 300 + 420 * openness
            secondFormantHz = 950 + 250 * openness
            mouthBrightness = 0.45 + 0.55 * openness
            for harmonicNumber in range(1, harmonicCount + 1):
                harmonicHz = harmonicNumber * fundamentalHz
                harmonicWeights[harmonicNumber] = harmonicNumber ** -0.8 * (
                    math.exp(-((harmonicHz - firstFormantHz) / 260) ** 2)
                    + 0.8 * mouthBrightness * math.exp(-((harmonicHz - secondFormantHz) / 320) ** 2)
                    + 0.35 * mouthBrightness * math.exp(-((harmonicHz - 2500) / 450) ** 2)
                    + 0.1 * mouthBrightness
                )
        voiced = sum(harmonicWeights[harmonicNumber] * math.sin(harmonicNumber * phase) for harmonicNumber in range(1, harmonicCount + 1))
        breath = BREATH_LEVEL * openness * breathNoise[sampleIndex]
        # Swells with the open mouth, and eases in: an abrupt start is the other giveaway.
        envelope = smoothstep(0.0, 0.12, progress) * (1 - smoothstep(0.78, 1.0, progress)) * (0.7 + 0.3 * openness)
        samples.append(envelope * (voiced + breath))
    return samples


def bandpass(samples, centerHz, quality):
    angularFrequency = 2 * math.pi * centerHz / SAMPLE_RATE
    alpha = math.sin(angularFrequency) / (2 * quality)
    normalizer = 1 + alpha
    feedforward = (alpha / normalizer, 0.0, -alpha / normalizer)
    feedback = (-2 * math.cos(angularFrequency) / normalizer, (1 - alpha) / normalizer)
    filtered = []
    previousInputs = [0.0, 0.0]
    previousOutputs = [0.0, 0.0]
    for eachSample in samples:
        output = (
            feedforward[0] * eachSample + feedforward[1] * previousInputs[0] + feedforward[2] * previousInputs[1]
            - feedback[0] * previousOutputs[0] - feedback[1] * previousOutputs[1]
        )
        previousInputs = [eachSample, previousInputs[0]]
        previousOutputs = [output, previousOutputs[0]]
        filtered.append(output)
    return filtered


def bandLimitedSquare(frequencyHz, seconds):
    # Odd harmonics only, stopping before Nyquist so the bell doesn't alias into a buzz.
    oddHarmonics = range(1, int(12000 / frequencyHz) + 1, 2)
    return sum(math.sin(2 * math.pi * eachHarmonic * frequencyHz * seconds) / eachHarmonic for eachHarmonic in oddHarmonics)


def synthesizeCowbell():
    hitSeconds = 0.45
    hits = [(0.0, 1.0), (0.21, 0.75)]
    totalSamples = int((hits[-1][0] + hitSeconds) * SAMPLE_RATE)
    mixed = [0.0] * totalSamples
    for hitStartSeconds, hitGain in hits:
        hitStartSample = int(hitStartSeconds * SAMPLE_RATE)
        for sampleIndex in range(int(hitSeconds * SAMPLE_RATE)):
            seconds = sampleIndex / SAMPLE_RATE
            # The 808's two detuned square oscillators; a fast clack, then a ringing tail.
            tone = bandLimitedSquare(587, seconds) + 0.8 * bandLimitedSquare(845, seconds)
            envelope = 0.65 * math.exp(-seconds / 0.012) + 0.35 * math.exp(-seconds / 0.13)
            envelope *= min(seconds / 0.001, 1.0) * (1 - smoothstep(hitSeconds - 0.06, hitSeconds, seconds))
            mixed[hitStartSample + sampleIndex] += hitGain * envelope * tone
    return bandpass(mixed, 1300, 0.8)


def writeMp3(samples, fileName, peakLevel=0.85):
    peak = max(abs(eachSample) for eachSample in samples) or 1.0
    pcmFrames = b"".join(struct.pack("<h", int(32767 * peakLevel * eachSample / peak)) for eachSample in samples)
    with tempfile.TemporaryDirectory() as workDirectory:
        wavPath = os.path.join(workDirectory, "sound.wav")
        with wave.open(wavPath, "wb") as wavFile:
            wavFile.setnchannels(1)
            wavFile.setsampwidth(2)
            wavFile.setframerate(SAMPLE_RATE)
            wavFile.writeframes(pcmFrames)
        mp3Path = os.path.join(soundsDirectory, fileName)
        subprocess.run(["lame", "--quiet", "-b", "128", wavPath, mp3Path], check=True)
    print(f"wrote {mp3Path}")


if __name__ == "__main__":
    for voiceName, voiceSettings in MOO_VOICES.items():
        writeMp3(synthesizeMoo(**voiceSettings), f"moo-{voiceName}.mp3", MOO_PEAK_LEVEL)
    writeMp3(synthesizeCowbell(), "cowbell.mp3")
