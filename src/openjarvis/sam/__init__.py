"""Sam — Patricks persönliche, symbiotische Intelligenz.

A personal-partner layer on top of OpenJarvis, inspired by the idea of a
symbiotic AI companion: it remembers (second brain), protects (guardian),
acts on your behalf within explicit limits (autonomy core) and talks to
you with a consistent character (voice lines + persona prompt).

All modules are dependency-free (stdlib + sqlite) so they run on any device.
"""

from openjarvis.sam.autonomy import (
    ActionQueue,
    AutonomyLevel,
    AutonomyPolicy,
    Decision,
    InboundMessage,
)
from openjarvis.sam.brain import SecondBrain
from openjarvis.sam.guardian import Guardian, ThreatReport
from openjarvis.sam.voice import VoiceLines

__all__ = [
    "ActionQueue",
    "AutonomyLevel",
    "AutonomyPolicy",
    "Decision",
    "Guardian",
    "InboundMessage",
    "SecondBrain",
    "ThreatReport",
    "VoiceLines",
]
