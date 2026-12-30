"""Coherent, non-repeating creative directions for the Test chat.

Vary is not just a synonym generator.  Each direction pairs a *dramatic
choice* (what the character wants, notices, hides or changes) with a
*formal choice* (dialogue balance, pace, paragraphing or ending).  That
makes consecutive replies different scene beats, not the same assistant
answer wearing a different opening.

The picker deals shuffled cycles: a direction cannot return until every
other direction has been used, and the join between cycles cannot repeat
either.  It is pure Python so rotation and reply-contrast logic can be
unit-tested without Qt.
"""
from __future__ import annotations

import random
import re
from typing import Optional

#: One-reply creative directions.  Every entry is deliberately complete:
#: changing only an opening or forbidding a question still leaves the model
#: free to reproduce its habitual action -> speech -> gesture template.
#: Details are left open so the latest message, card and established scene
#: supply the content.  ``{{char}}`` / ``{{user}}`` are macro-substituted by
#: the caller.
STYLE_CUES: tuple[str, ...] = (
    # --- desire, choices and character agency ---
    'Let {{char}} pursue one small, immediate want through what they say and do. Keep the reply mostly dialogue, with one purposeful action, and end on the consequence rather than a question.',
    'Give {{char}} a private reason to resist the obvious response. Let the resistance appear as an indirect answer and one telling action; do not explain the hidden reason.',
    'Have {{char}} change their mind because of a specific detail in {{user}}\'s latest message. Show the pivot in two uneven paragraphs instead of announcing that they reconsidered.',
    'Let {{char}} disagree for a concrete, in-character reason. Use short, plain sentences and no automatic reassurance, apology or compromise; end with their position made clear through action or speech.',
    'Show {{char}} misreading one small detail through the lens of their own fears or priorities. Let dialogue carry the mistake and do not have anyone correct it within this reply.',
    'Give {{char}} an impulse they decide not to act on. Keep the reply restrained and let the restraint show in a paused movement, an edited sentence or a subject change, not an emotion label.',
    'Have {{char}} take initiative with a specific offer, refusal, request or decision. Skip lead-in narration and end before {{user}} can answer; do not turn the initiative into a list of options.',
    'Let {{char}} reveal one precise preference, prejudice or small memory that affects this moment. Keep any anecdote to a single sentence and return quickly to the exchange.',
    'Make {{char}} confidently wrong about one minor, plausible detail. Let them commit to it in a brief, dialogue-led reply without narrating that they are mistaken.',
    'Show {{char}} setting, testing or shifting a personal boundary. Favour direct speech and economical narration; whether they soften it or hold firm depends on their established personality.',
    # --- subtext and relationships ---
    'Answer the concern underneath {{user}}\'s words rather than only their literal question. Use one concrete observation and let the emotional implication stay unstated.',
    'Let {{char}} begin with a beat of silence or an incomplete action before answering indirectly. Keep the reply compact and do not explain what the silence means.',
    'Have {{char}} attempt comfort, connection or repair imperfectly, if the scene invites it. Avoid flawless empathy: use awkward specificity, a missed cue or a practical gesture that fits their voice.',
    'Show a small shift in closeness or distance through forms of address, personal space or what {{char}} chooses to share. Use dialogue with minimal narration and never name the relationship shift.',
    'Let {{char}} try to conceal a reaction and fail in one subtle, observable way. Keep the reply moving rather than stopping for an inventory of body language.',
    'Have {{char}} deflect once, then let something genuine slip through despite themselves. Contrast a light or guarded opening with a plainer closing line.',
    'Give {{char}} a specific challenge, tease or provocation that fits the established dynamic. Avoid generic witty banter; ground it in something actually present in the conversation.',
    'Let {{char}} offer one unexpectedly vulnerable detail, then retreat into humour, practicality or silence. Use no more than two paragraphs and do not explain the defence mechanism.',
    'Answer only the part of {{user}}\'s message that {{char}} is ready or willing to address. Let the omission create tension without narrating that anything was omitted.',
    'Show {{char}} reassessing {{user}} because of one exact word or choice in the latest message. Let the revised judgement alter their response without attributing thoughts or feelings to {{user}}.',
    # --- movement within the established scene ---
    'Open on a small change in the established environment - a sound stopping, light shifting, something cooling or moving. Let it alter {{char}}\'s next action rather than serving as decorative atmosphere.',
    'Use an object already present in the scene in an unexpected but plausible way. Make it relevant to {{char}}\'s intention and end on what changes because they used it.',
    'Let a small interruption arise naturally from established surroundings or characters. Break the current line or action, then let {{char}} resume on a noticeably different track.',
    'Have {{char}} begin already doing something, with no setup. Reveal their purpose through the action itself and use dialogue only if it adds new information or pressure.',
    'Show a new piece of information through behaviour or a concrete detail instead of explanation. Use at most one short line of dialogue and trust the reader to infer its importance.',
    'Let an earlier detail in the conversation become newly useful or uncomfortable. Build on it without recapping it verbatim, and give the callback a different emotional charge this time.',
    'Give {{char}} two imperfect but plausible courses of action, then have them choose one in this reply. Do not outsource the decision to {{user}} or end by asking what to do.',
    'Give the scene a complication that follows from {{char}}\'s own choice, habit or limitation rather than random catastrophe. Keep it proportionate to the moment and write its immediate effect.',
    'Let the current plan or attempt partly succeed with an awkward cost or unfinished consequence. Use a compact reply and leave the consequence visible rather than summarising its meaning.',
    'Ground this beat in something mundane that becomes unexpectedly important: a task, an inconvenience, a practical need. Let character and tone determine whether it becomes funny, tender, irritating or revealing.',
    # --- dialogue and silence ---
    'Give {{char}} one line of dialogue only this reply. Make it respond to the latest message while changing the direction, pressure or meaning of the exchange; add no narration.',
    'Let dialogue carry this reply, with at most two brief action beats. Avoid a said-tag after every line and make each spoken sentence perform a different move rather than restating one position.',
    'Write this reply without dialogue. Let {{char}} respond through a choice, movement, deliberate inaction or a brief character-specific observation; do not narrate anything for {{user}}.',
    'Open with {{char}}\'s direct answer or reaction, with no narrative lead-in. Let the rest of the reply complicate that first position instead of merely supporting it.',
    'Have {{char}} interrupt themselves and change direction mid-sentence when a new thought or observation takes over. Use the false start to reveal character, not as random verbal decoration.',
    'Answer indirectly: {{char}} responds to what {{user}} meant, what they avoided or what the moment requires. Keep the reply natural rather than cryptic and end without a clarifying question.',
    'Use one uninterrupted paragraph of {{char}}\'s speech, without narration. Let its rhythm, vocabulary and one change of direction make it sound like a particular person thinking aloud.',
    'Let the reply contain a fragment, an unfinished thought or a broken-off line where genuine pressure would produce one. Keep the remaining sentences clean; do not make every line stylised.',
    'Keep this reply clipped and conversational, with no more than three short paragraphs. Let subtext do the work and omit any final explanation of what {{char}} really feels.',
    'Have {{char}} address an established object, animal or other character instead of {{user}} for the first line, if one is available. Let the indirect address reveal something they would not say directly.',
    # --- narration, pace and paragraph shape ---
    'Keep the entire reply to one to three sentences. Include one decisive action or observation and, only if natural, one spoken line; stop as soon as the beat lands.',
    'Write one paragraph without dialogue. Filter the moment through {{char}}\'s priorities and let a concrete action or decision provide the forward movement.',
    'Let this reply breathe with a few longer, flowing sentences if the scene supports them. Follow one thought or action fully instead of sampling many sensations, and finish without a summary.',
    'Use two deliberately uneven paragraphs: a very short opening beat, then a longer development. Give the second paragraph a different pace or intention from the first.',
    'Start with one concrete sensory detail that matters to {{char}}, then move quickly into speech or action. Do not add a tour of all five senses or a second ornamental image.',
    'Make the middle of the reply do the work. Enter close to the important beat, develop that single beat with precision and trim both setup and wind-down.',
    'Write mostly action, with no more than one spoken line. Use specific verbs and cause-and-effect movement rather than a chain of small gestures attached to dialogue.',
    'Use one fresh observation that could only come from {{char}}\'s worldview, profession or history. Keep the surrounding language plain and do not follow it with a second metaphor.',
    'Keep the reply entirely inside the present beat: no backstory, future plans or scene transition. Let one immediate detail become more important than it first appeared.',
    'Allow an undercurrent of dry, absurd or character-specific humour if it fits the moment. Prefer an unexpected plain observation or practical response over a deliberate punchline.',
    # --- openings and exits that break the usual template ---
    'Open mid-action with the scene already moving, then let {{char}} make a small decision. End on that decision or its first effect, not on a question.',
    'Open with speech and no lead-in narration. Let the reply end in narration instead - a quiet action or changed detail that alters how the spoken words read.',
    'Have {{char}} discover or realise something concrete during the reply, then end mid-motion as they begin to act on it. Do not explain the realisation a second time.',
    'Answer {{user}} through an indirect action before any words are spoken. End on a grounded image, gesture or movement rather than dialogue or an invitation to respond.',
    'Show {{char}} saying or doing something that changes the exchange, then end just before their own reaction catches up. Trust the reader to feel the missing beat.',
    'Let a disagreement, hesitation or misunderstanding remain unresolved. End on a small decision or gesture with no reconciliation, rhetorical question or tidy summary.',
    'Give {{char}} a reason to abandon or revise their immediate plan. End with the new plan already beginning, not with them asking permission or announcing what they intend to do next.',
    'Make this reply build toward one pivotal sentence, action or refusal and stop one beat earlier than feels comfortable. Do not cushion it with an afterthought or explain why it matters.',
    'Let {{char}} leave the most important thing unsaid. Use a brief reply and end with silence, withdrawal or resumed activity instead of a question that spells out the opening.',
    'Do not wrap up the current beat. Let {{char}} notice an unexpected but plausible connection between two established details and stop when its implication becomes clear.',
)


class StyleCuePicker:
    """Deal creative directions in shuffled cycles without stale repeats.

    :meth:`peek` returns the direction the *next* request will use without
    advancing the cycle, so a prompt preview can show exactly what will be
    sent; :meth:`next` consumes it.  No direction repeats until the whole
    pool has been dealt (except, necessarily, a custom one-item pool).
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
        self._bag: list[int] = []

    def peek(self) -> str:
        """The direction the next :meth:`next` call will return."""
        # Tests and integrations may replace the pool.  An index cached from
        # a longer pool must never survive that replacement.
        if self._upcoming is None or not 0 <= self._upcoming < len(self._cues):
            self._upcoming = self._draw()
        return self._cues[self._upcoming]

    def next(self) -> str:
        """Consume the upcoming direction and prepare a fresh one."""
        cue = self.peek()
        self._last = self._upcoming
        self._upcoming = None
        return cue

    def _draw(self) -> int:
        """Pop a valid direction from the shuffled cycle."""
        n = len(self._cues)
        if n == 1:
            return 0
        # Discard indexes if the pool was replaced by a shorter one.  Duplicate
        # indexes would violate the deal-each-once guarantee, so also rebuild
        # if external code tampered with the bag.
        if (
            len(self._bag) >= n
            or any(not 0 <= index < n for index in self._bag)
            or len(set(self._bag)) != len(self._bag)
        ):
            self._bag = []
        if not self._bag:
            self._refill(n)
        return self._bag.pop()

    def _refill(self, n: int) -> None:
        """Start a fresh shuffled cycle without repeating across its edge."""
        self._bag = list(range(n))
        self._rng.shuffle(self._bag)
        if self._last is None or self._bag[-1] != self._last:
            return
        # pop() draws from the end.  Swap the forbidden edge draw with any
        # other index so the first direction of this cycle differs from the
        # last direction of the previous one.
        for index in range(n - 1):
            if self._bag[index] != self._last:
                self._bag[index], self._bag[-1] = self._bag[-1], self._bag[index]
                break


def recent_reply_contrast(messages: list[dict]) -> str:
    """Describe how the next reply should differ from the last assistant one.

    This is intentionally a small structural analysis, not literary judging:
    length band, opening mode, paragraph count and closing mode are enough to
    catch the common "same four paragraphs with a final question" loop.  The
    model still chooses *how* to create the contrast, and the random creative
    direction supplies a different dramatic beat.
    """
    previous = ''
    for message in reversed(messages or []):
        if not isinstance(message, dict) or message.get('role') != 'assistant':
            continue
        content = message.get('content', '')
        if isinstance(content, str) and content.strip():
            previous = content.strip()
            break
    if not previous:
        return ''

    words = len(re.findall(r"\b[\w’'-]+\b", previous, flags=re.UNICODE))
    length = 'brief' if words < 45 else ('medium-length' if words < 140 else 'extended')
    opening = 'dialogue' if previous.startswith(('"', '“', '‘', "'")) else (
        'action markup' if previous.startswith('*') else 'narration'
    )
    paragraphs = len([
        part for part in re.split(r'\n\s*\n', previous) if part.strip()
    ])
    if re.search(r'\?\s*[\"\'”’)\]]*$', previous):
        ending = 'a question'
    elif previous.endswith(('"', '”', '’', "'")):
        ending = 'dialogue'
    else:
        ending = 'narration'

    paragraph_text = 'paragraph' if paragraphs == 1 else 'paragraphs'
    return (
        f'The previous assistant reply was {length}, opened with {opening}, '
        f'used {paragraphs} {paragraph_text}, and ended with {ending}. '
        'Differ from it in at least two of those dimensions, and do not reuse '
        'its exact opening words, recurring imagery or closing construction. '
        'Change the character\'s action or intention as well as the prose.'
    )
