"""Rotating per-reply style cues for the Test chat.

A style cue is a short directive ("open mid-action", "keep it clipped")
that is appended to the request's trailing instructions for one reply
only.  Rotating the cue every generation keeps replies from settling into
one fixed shape (same opening, same paragraph beats, same closing
question) while the long-term writing guidance stays in the main prompt.

The pool is grouped by what a cue works on, but the groups are only a
reading aid — the picker draws uniformly from the flat tuple so every
cue is equally likely and the rotation never repeats the previous cue.

The picker is a pure Python class so it can be unit-tested without Qt;
:class:`src.ui.test_tab.TestTab` owns one instance per chat tab.
"""
from __future__ import annotations

import random
from typing import Optional

#: One-reply writing directives.  ``{{char}}`` / ``{{user}}`` are macro
#: substituted by the caller, like every other prompt text.  Order within
#: a group is irrelevant (the picker shuffles); grouping only documents
#: what each cue targets.
STYLE_CUES: tuple[str, ...] = (
    # --- how the reply opens ---
    'Open this reply with {{char}} speaking; no lead-in narration.',
    'Open mid-action: the scene is already moving when the reply starts.',
    'Open on a concrete sensory detail (a sound, a texture, a smell), not on '
    'an emotion.',
    'Open with a thought or observation before anyone speaks.',
    'Open on {{char}} reacting to what {{user}} just said — one beat, '
    'nothing else.',
    'Open with {{char}} already talking, mid-sentence.',
    'Open on movement: {{char}} is doing something with their hands before '
    'any words appear.',
    'Open on the setting: let where they are shape the first line.',
    'Open with a small stumble — a misheard word, a dropped thing, a '
    'false start.',
    'Open quiet: low-key energy, no big reaction.',
    'Open late in the scene: skip the setup, start closer to the point '
    'that matters.',
    'Open with {{char}} addressing someone or something other than '
    '{{user}}.',
    # --- sentence and paragraph rhythm ---
    'Keep this reply short and clipped; let subtext do the work.',
    'Let this reply breathe: longer, flowing sentences with a natural rhythm.',
    'Let sentence length swing - a very short sentence right after a long one.',
    'Vary the paragraph shape; a single short line is allowed if it lands.',
    'Write this reply in short paragraphs, one beat each.',
    'Give one idea a whole longer paragraph this reply; keep the rest lean.',
    'Make the middle of the reply do the work; trim the setup and the '
    'wind-down.',
    'Start sentences differently; no two consecutive sentences may share '
    'a shape.',
    'Use an occasional fragment. Like this. Where it lands.',
    'Slow down for the important beat: give it a sentence all by itself.',
    'Keep this reply brief - three short paragraphs at most.',
    'Let a thought trail off unfinished, mid-sentence, where giving up on '
    'it fits.',
    'Break one long sentence in two; cut the connective tissue between '
    'clauses.',
    # --- dialogue ---
    'Let the dialogue carry the scene; keep narration minimal.',
    'Break one line of dialogue in the middle with an action, then finish '
    'the line.',
    'Have {{char}} interrupt themselves and change direction mid-sentence.',
    'Give {{char}} one line of dialogue only this reply, and make it count.',
    'Let {{char}} fumble one word - a slip, a mumble, a wrong name they '
    'correct.',
    'Have {{char}} pick up a word {{user}} used and turn it over before '
    'answering.',
    'Write this reply with no dialogue at all; actions and thoughts only.',
    'Answer indirectly: {{char}} responds to what {{user}} meant, not what '
    'they said.',
    'Let {{char}} answer a question with a question once - curiosity, not '
    'evasion.',
    'Vary how you attribute dialogue; not every line needs a said-tag.',
    # --- interiority ---
    'Give {{char}} a beat of silence - a reaction - before they speak.',
    'Let one private thought of {{char}}\'s slip through, unspoken.',
    'Show {{char}} noticing something about {{user}} they would never say '
    'aloud.',
    'Give {{char}} a moment of doubt, then a decision.',
    'Let {{char}}\'s mood shift once during the reply - show the turn, '
    'not the label.',
    'Show {{char}} wanting to say more and choosing not to.',
    # --- concrete detail ---
    'Show {{char}}\'s mood through a small physical habit instead of naming '
    'the feeling.',
    'Include one imperfect, human detail: an interruption, a trailing-off, a '
    'mundane observation.',
    'Focus on one specific object or detail in the environment this reply.',
    'Anchor this reply in a sense other than sight: sound, touch, smell, '
    'or temperature.',
    'Mention the light this reply - time of day, how and where it falls.',
    'Let the weather or the temperature into the scene.',
    'Ground the scene in an object {{char}} keeps handling or fidgeting '
    'with.',
    'Include one background detail happening beyond the conversation '
    '(other people, noise, weather).',
    'Give one piece of the environment a small change between the start '
    'and the end of the reply.',
    # --- character voice ---
    'Use one word or phrase {{char}} would say that a generic narrator '
    'would not.',
    'Let {{char}}\'s level of formality show in the dialogue this reply.',
    'Have {{char}} deflect with humor once instead of answering straight.',
    'Let {{char}} be blunt this time: no hedging, no softening.',
    'Show one thing {{char}} is good at through how they do it, not by '
    'saying it.',
    'Let {{char}} be wrong about something small and not realize it.',
    'Have {{char}} hold the opposite of their usual tone for one beat '
    '(the joke from the serious one, the softness from the sharp one).',
    # --- how the reply ends ---
    'End on an image or an action, not on dialogue and not on a question.',
    'Do not end with a question to {{user}} this time.',
    'End mid-motion: leave {{char}} in the middle of doing something.',
    'End on a single line of dialogue that changes the subject.',
    'End on a small decision or gesture, not a summary.',
    'End with {{char}} waiting - the ball in {{user}}\'s court, no '
    'question asked.',
    'End one beat earlier than feels natural; trust the reader to keep up.',
    'Do not wrap the scene up; leave it open.',
    # --- craft guardrails ---
    'Skip the tidy metaphor; keep the imagery plain and grounded.',
    'Avoid recapping what just happened; the reader was there.',
    'Prefer a plain precise verb over an adverb propping up a weak one.',
    'Allow one metaphor maximum this reply, and make it a small one.',
    'Do not name the emotion; show what the body does instead.',
    'Break up any list of three; no tidy enumerations this reply.',
    'Keep the vocabulary ordinary; no rare or ornate words.',
    'Let subtext stay under the surface; do not explain it.',
    'Stay inside the current beat; no scene transitions this reply.',
)


class StyleCuePicker:
    """Turn-to-turn style cue rotation that never repeats in a row.

    :meth:`peek` returns the cue the *next* request will use without
    advancing the rotation, so a prompt preview can show exactly what will
    be sent; :meth:`next` consumes that cue, and the following generation
    gets a different one.
    """

    def __init__(
        self,
        rng: Optional[random.Random] = None,
        cues: Optional[tuple[str, ...]] = None,
    ) -> None:
        self._rng = rng if rng is not None else random.Random()
        self._cues = tuple(cues) if cues is not None else STYLE_CUES
        if not self._cues:
            raise ValueError('need at least one style cue')
        self._last: Optional[int] = None
        self._upcoming: Optional[int] = None

    def peek(self) -> str:
        """The cue the next :meth:`next` call will return (without advancing)."""
        # A cached index can go stale when the cue pool is swapped for a
        # shorter one (tests inject single-cue pools); re-draw rather than
        # index out of range.
        if self._upcoming is None or not 0 <= self._upcoming < len(self._cues):
            self._upcoming = self._draw()
        return self._cues[self._upcoming]

    def next(self) -> str:
        """Consume the upcoming cue and advance the rotation."""
        cue = self.peek()
        self._last = self._upcoming
        self._upcoming = None
        return cue

    def _draw(self) -> int:
        """A random cue index that differs from the last used one."""
        n = len(self._cues)
        if n == 1:
            return 0
        if self._last is None:
            return self._rng.randrange(n)
        choice = self._rng.randrange(n - 1)
        # Sample n-1 slots and skip over the last-used index so every other
        # cue stays equally likely.
        return choice + 1 if choice >= self._last else choice
