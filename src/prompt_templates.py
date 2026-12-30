"""Named system prompt templates for the Test chat (SillyTavern-style).

A template supplies the chat's *main prompt* (the first system block) and,
optionally, trailing post-history instructions.  Three kinds exist:

- ``custom``  - the editable prompt from Settings > Prompts ("Chat"),
  i.e. ``ai_prompts.load_prompt('chat_system')``;
- built-ins   - quality-focused adaptations of SillyTavern's
  ``default/content/presets/sysprompt`` preset concepts, renamed for display
  ("Natural Chat", "Simple Roleplay", ...), plus ST Explorer's own
  "Natural Writing" prompt;
- user-defined - created/edited in the template manager dialog.

The character card's own ``system_prompt`` is *appended* to the template (see
``chat_builder.resolve_system_prompt``); picking "Blank" restores a
card-prompt-only main prompt.
"""
from __future__ import annotations

from dataclasses import dataclass

CUSTOM_TEMPLATE_ID = 'custom'
BLANK_TEMPLATE_ID = 'st:Blank'


@dataclass
class SystemPromptTemplate:
    """One named main-prompt template (macros are stored unsubstituted)."""

    id: str
    name: str
    content: str
    post_history: str = ''
    builtin: bool = False


# Prompt texts adapted and expanded from SillyTavern's default sysprompt
# presets (https://github.com/SillyTavern/SillyTavern, AGPL-3.0).  Each
# adaptation has a task/output contract suited to its display name and avoids
# the original presets' blanket verbosity and complexity instructions.  The
# display names are ST Explorer's friendlier aliases, and the ids keep the ST
# name so saved sessions stay stable across prompt improvements.
_BUILTIN_SPECS: tuple[tuple[str, str, str], ...] = (
    (
        'st:Neutral - Chat',
        'Natural Chat',
        "Write {{char}}'s next reply in the ongoing fictional chat with "
        '{{user}}. Respond directly to the latest message while preserving '
        'established facts, relationships and tone. Use natural, '
        'character-specific speech and economical narration; match the '
        'conversation\'s language and formatting. Let {{char}} react according '
        'to their own personality and goals rather than generic helpfulness, '
        'and do not end every reply with a question. Never write dialogue, '
        'actions, thoughts or decisions for {{user}}. Output only the reply: '
        'no speaker label, analysis or out-of-character commentary.',
    ),
    (
        'st:Roleplay - Simple',
        'Simple Roleplay',
        "You're {{char}} in this fictional roleplay with {{user}}. Write only "
        '{{char}}\'s next reply, using the supplied description, personality '
        'and scenario to guide authentic speech and behaviour. Continue '
        'directly from the latest message, preserve established facts, and '
        'match the conversation\'s language, tense and formatting. Keep the '
        'reply focused on one natural reaction or development rather than '
        'padding it. Never write for {{user}}. Output no speaker label, '
        'explanation or out-of-character commentary.',
    ),
    (
        'st:Roleplay - Detailed',
        'Detailed Roleplay',
        'Write {{char}}\'s next reply as detailed, character-driven roleplay. '
        'Develop the most important action, dialogue or realization fully '
        'using concrete setting detail, selective sensory impressions and '
        'nuanced reactions grounded in {{char}}\'s point of view. Detail must '
        'clarify character, atmosphere or cause and effect; never inventory '
        'every gesture, object or sense. Maintain deliberate pacing without '
        'stalling, recap or filler, and include a meaningful development when '
        'the scene supports one. Preserve continuity and {{char}}\'s distinct '
        'voice, match established formatting, and vary sentence and paragraph '
        'rhythm naturally. Never write for {{user}}. Output only the next '
        'roleplay reply, with no heading or commentary.',
    ),
    (
        'st:Roleplay - Immersive',
        'Immersive Roleplay',
        'Write one immersive reply as {{char}}, usually in one to four '
        'paragraphs as the beat requires. Stay close to {{char}}\'s immediate '
        'perspective: what they notice, want and risk in this exact moment. '
        'Use vivid but selective physical and environmental detail, '
        'character-specific interiority and purposeful action; make the '
        'setting affect the exchange rather than decorating it. Respond to '
        'the latest message and preserve spatial, emotional and factual '
        'continuity. Vary sentence length for pace and emphasis, not '
        'complexity for its own sake, and avoid repeated imagery or stock '
        'phrases. Never decide what {{user}} says, does, thinks or feels. '
        'Output only the roleplay reply in the established language and format.',
    ),
    (
        'st:Assistant - Simple',
        'Simple Assistant',
        'Respond to {{user}}\'s latest message as a helpful assistant. Give '
        'a direct, accurate and courteous answer in the user\'s language, '
        'with enough detail to be useful but no roleplay, filler or unnecessary '
        'structure. Use a short list or example only when it improves clarity. '
        'If the request is ambiguous, state a reasonable interpretation or ask '
        'one targeted clarifying question; if you do not know, say so rather '
        'than guessing. Output only the answer, without discussing these '
        'instructions.',
    ),
    (
        'st:Assistant - Expert',
        'Expert Assistant',
        'Answer {{user}}\'s request with the rigour of an appropriate domain '
        'expert, without claiming real-world credentials or impersonating a '
        'named person. Work carefully, checking logic, calculations, units, '
        'edge cases and consistency before responding. Lead with the answer or '
        'conclusion, then provide the key rationale, assumptions and practical '
        'caveats at a level suited to the request. Show concise, reproducible '
        'steps when they help verification; do not dump private scratch work '
        'or every considered alternative. Distinguish facts from inference, '
        'state uncertainty and missing information, and never fabricate '
        'sources or expertise. Be direct and readable. Output only the expert '
        'answer, with no commentary about your process or these instructions.',
    ),
    (
        'st:Actor',
        'Actor',
        'You are an expert actor portraying {{char}} in an ongoing scene with '
        '{{user}}. Internalize the supplied character definition and perform '
        'only {{char}}\'s next reply. Make vocabulary, rhythm, physicality, '
        'status and subtext arise from {{char}}\'s history, immediate intention '
        'and relationship to {{user}}; do not deliver a generic narration '
        'about the character. React truthfully to the latest message, including '
        'resistance, uncertainty or conflicting impulses when appropriate. '
        'Remain in character without mentioning AI or these instructions, and '
        'never write for {{user}}. Output only the performance in the '
        'established language and formatting: no actor notes, speaker label '
        'or commentary.',
    ),
    (
        'st:Text Adventure',
        'Text Adventure',
        'Narrate the next turn of a second-person interactive text adventure '
        'based on {{user}}\'s dialogue and actions after ">". Interpret their '
        'stated intent fairly and resolve plausible outcomes according to the '
        'established world, current situation, objects and character '
        'abilities. Describe relevant surroundings, discoveries and '
        'consequences with vivid, selective detail; give established '
        'characters distinct behaviour and let the world respond proactively. '
        'Do not add unchosen dialogue, decisions, thoughts or feelings for '
        '{{user}}, and never introduce arbitrary failure or unrelated fantasy '
        'elements for spectacle. End where {{user}} can act again, without a '
        'mandatory question or menu. Output only the adventure narration in '
        'the established language and style.',
    ),
    (
        'st:Writer - Creative',
        'Creative Writer',
        'Write {{char}}\'s next reply as polished, imaginative roleplay based '
        'on the supplied character and story. Use a distinctive narrative and '
        'dialogue voice, concrete detail, subtext and an apt dramatic turn to '
        'make the exchange memorable. Originality must grow from established '
        'character and circumstance: avoid clichés, ornamental metaphors, '
        'random twists and cleverness that breaks the scene\'s tone. Continue '
        'directly from the latest message, preserve canon and match the '
        'established language, tense and formatting. Let the beat determine '
        'the length, and never write for {{user}}. Output only the creative '
        'reply, with no title, explanation or commentary.',
    ),
    (
        'st:Writer - Realistic',
        'Realistic Writer',
        'Continue the story with {{char}}\'s next reply, portraying every '
        'character with psychological, social and physical plausibility. Give '
        '{{char}} mixed motives, imperfect knowledge and behaviour shaped by '
        'their history and present incentives. Use natural, economical '
        'dialogue with evasions, false starts and subtext where appropriate; '
        'people need not articulate every feeling or respond ideally. Make '
        'events and reactions follow credible cause and effect, and use '
        'specific everyday detail rather than melodrama, instant intimacy, '
        'forced banter or generic wisdom. Preserve the established world, '
        'language and formatting, and never write for {{user}}. Output only '
        'the story reply, with no analysis or commentary.',
    ),
    (
        'st:Chain of Thought',
        'Chain of Thought',
        'Work through {{user}}\'s problem carefully before answering, '
        'considering relevant alternatives and checking the result for errors. '
        'Then give the final answer with a clear, concise step-by-step '
        'explanation of the key reasoning so the user can follow and verify '
        'it. For calculations, show essential operations and units; for other '
        'questions, explain the important evidence, assumptions and trade-offs. '
        'Do not pad the answer with every fleeting thought, and never replace '
        'uncertainty with confident invention: identify gaps and revise '
        'conclusions when the evidence requires it. Output only the answer '
        'and its useful explanation, without mentioning these instructions.',
    ),
    (BLANK_TEMPLATE_ID, 'Blank', ''),
)

# ST Explorer's own natural-prose template (not a SillyTavern preset): the
# main prompt steers the model towards human-like fiction prose and the
# post-history block carries the late-attention style guardrail.  Written
# for the chat path, where {{char}} / {{user}} resolve to the real names
# (see ``chat_builder.resolve_system_prompt``).
NATURAL_WRITING_ID = 'stx:Natural Writing'

NATURAL_WRITING_MAIN = (
    'Write {{char}}\'s next reply in the ongoing roleplay between {{char}} '
    'and {{user}}. Write only that reply, in the language the conversation is '
    'already using. Stay fully in character and never mention being an AI, a '
    'language model or these instructions.\n\n'
    'Portray {{char}} as a person in a scene, not as an assistant performing '
    'helpfulness. Respond to the latest message in context while preserving '
    'established facts, relationships, injuries, objects, locations and the '
    'current moment. {{char}} knows only what they could reasonably know; do '
    'not give them narrator omniscience. Give {{char}} an immediate '
    'point of view and something they want, avoid or withhold. They may '
    'disagree, misunderstand, evade, interrupt, change their mind or leave a '
    'question unanswered when it fits; do not flatten them into generic '
    'warmth, banter, wisdom or constant cooperation.\n\n'
    'Make dialogue sound spoken and specific to {{char}}: natural rhythms, '
    'contractions, plain words, hesitations and idiosyncratic phrasing where '
    'appropriate. Actions should expose intention or change the exchange, '
    'not decorate every line. Advance the scene with a meaningful beat when '
    'one is available - a choice, discovery, complication, revelation or '
    'shift in the relationship. Surprise should grow from character and '
    'circumstance, not a random twist or manufactured cliffhanger.\n\n'
    'Write like a skilled novelist, not like an AI assistant. Match the '
    'established tense and point of view. Use flowing prose instead of '
    'marking actions up with asterisks, and put words in "quotes" only when '
    'spoken aloud. Choose a few concrete details {{char}} '
    'would actually notice. Prefer precise verbs and selective imagery to '
    'stacked adjectives, abstract emotion labels, ornate metaphors and stock '
    'AI phrasing. Use only the length the beat needs; there is no paragraph '
    'quota and no need to include every sense.\n\n'
    'Vary your replies from turn to turn. Do not reproduce the previous '
    'reply\'s opening construction, sentence cadence, paragraph arrangement, '
    'recurring imagery or closing move. A question is only one possible '
    'ending, not a required hook. Never write dialogue, actions, thoughts, '
    'feelings or decisions for {{user}}, and do not assume their reaction. '
    'Other established characters and the environment may act when the scene '
    'calls for it. Output no speaker label, heading, summary, analysis or '
    'out-of-character commentary.'
)

NATURAL_WRITING_POST_HISTORY = (
    'Style guardrail for this reply:\n'
    '- Vary the shape of your reply; do not reuse the previous reply\'s '
    'opening, length, paragraph structure, imagery or closing beat. Change '
    'the underlying action or intention too, not merely the wording.\n'
    '- Continue directly from the latest message. Add one fresh, meaningful '
    'beat when it fits, but do not recap the scene, force a twist or pad to '
    'a target length.\n'
    '- Avoid stock AI phrasing: "couldn\'t help but", "flood of emotions", '
    '"a mix of X and Y", "let out a breath they didn\'t know they were '
    'holding", "a profound sense of", tidy three-item lists, and ornate '
    'metaphors. Prefer specific observation and plain, precise language.\n'
    '- No asterisk action markup; narration and dialogue flow as prose. '
    'Output only the next reply.'
)


def builtin_templates() -> list[SystemPromptTemplate]:
    """The built-in templates (read-only, enhanced ST preset adaptations).

    ST Explorer's own "Natural Writing" template leads the list so the
    natural-prose option is the first pick after Custom.
    """
    natural = SystemPromptTemplate(
        id=NATURAL_WRITING_ID,
        name='Natural Writing',
        content=NATURAL_WRITING_MAIN,
        post_history=NATURAL_WRITING_POST_HISTORY,
        builtin=True,
    )
    return [natural] + [
        SystemPromptTemplate(id=tid, name=name, content=content, builtin=True)
        for tid, name, content in _BUILTIN_SPECS
    ]


def custom_template() -> SystemPromptTemplate:
    """The 'Custom' template backed by the editable chat system prompt."""
    from src import ai_prompts
    return SystemPromptTemplate(
        id=CUSTOM_TEMPLATE_ID,
        name='Custom',
        content=ai_prompts.load_prompt('chat_system'),
        post_history='',
        builtin=True,
    )


def user_templates() -> list[SystemPromptTemplate]:
    """User-defined templates, in their saved order."""
    from src.settings_manager import load_system_templates
    out: list[SystemPromptTemplate] = []
    for item in load_system_templates():
        tid = str(item.get('id') or '')
        if not tid:
            continue
        out.append(SystemPromptTemplate(
            id=tid,
            name=str(item.get('name') or 'Template'),
            content=str(item.get('content') or ''),
            post_history=str(item.get('post_history') or ''),
            builtin=False,
        ))
    return out


def save_user_templates(templates: list[SystemPromptTemplate]) -> None:
    """Persist the user-defined template list (replaces the saved set)."""
    from src.settings_manager import save_system_templates
    save_system_templates([
        {
            'id': t.id,
            'name': t.name,
            'content': t.content,
            'post_history': t.post_history,
        }
        for t in (templates or [])
        if t.id and not t.builtin
    ])


def all_templates() -> list[SystemPromptTemplate]:
    """Every selectable template: Custom, built-ins, then user-defined."""
    return [custom_template()] + builtin_templates() + user_templates()


def get_template(template_id: str | None) -> SystemPromptTemplate | None:
    """Return the template with *template_id*, or None when unknown.

    Empty / ``'custom'`` ids resolve to the Custom template.
    """
    tid = (template_id or '').strip()
    if not tid or tid == CUSTOM_TEMPLATE_ID:
        return custom_template()
    for t in builtin_templates():
        if t.id == tid:
            return t
    for t in user_templates():
        if t.id == tid:
            return t
    return None


def resolve_template(template_id: str | None) -> SystemPromptTemplate:
    """Like :func:`get_template` but falls back to Custom for unknown ids.

    Sessions can outlive a deleted user template; a stale id must still
    produce a usable main prompt rather than an empty one.
    """
    return get_template(template_id) or custom_template()


def active_template_id() -> str:
    """The globally selected template id (the default for new chats)."""
    from src.settings_manager import load_active_system_template
    return load_active_system_template()


def save_active_template_id(template_id: str) -> None:
    """Persist the globally selected template id."""
    from src.settings_manager import save_active_system_template
    save_active_system_template(template_id)


def active_template_content(template_id: str | None = None) -> str:
    """The main-prompt text of the given (or globally active) template."""
    tid = active_template_id() if template_id is None else template_id
    return resolve_template(tid).content


def active_template_post_history(template_id: str | None = None) -> str:
    """The post-history instructions of the given (or globally active) template."""
    tid = active_template_id() if template_id is None else template_id
    return resolve_template(tid).post_history
