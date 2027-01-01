v1.1.1

Changes:
-The shared character sidebar now shows each card as a large portrait with the character's name underneath, in the same card style as the Library grid, replacing the compact rows whose small portrait sat to the left of the name and was hard to make out. The token count moved onto the portrait as a badge in its lower-right corner - the same spot the Library grid uses, opposite the favorite star - and rows still load and scroll the same way.
-The Library tab's "Filter by tags:" label is now the button that opens the tag picker, replacing the separate "Select Tags..." button that used to sit next to it.
-Popup windows remember their size and position now: the image viewer and gallery lightbox, chat memory, chat objectives, the character wizard, the duplicate scanner, library statistics, the collections manager, the context inspector, the library check, the character book editor, the extensions editor, and batch generate all reopen the way the user left them.
-Trimmed the dead space between the character sidebar and the tabs: the sidebar's inner right margin and the gap before the tab pages are slimmer now, keeping just a small buffer next to the sidebar's divider line.

Fixes:
-Fixed the Library tab's collection drop-down ("All Cards") looking like a push button instead of matching the drop-down menus beside it; it now shares the combo styling in both themes.
-Fixed the image viewer painting the empty space around a picture in a hard-coded grey; the letterbox area now uses the theme background in dark and light mode and follows a theme switch.

v1.1.0

Changes:
-Redesigned the entire interface around one cohesive, modern design system shared by every tab, dialog, and both themes.
-Light and dark modes now use a new semantic palette with improved contrast and a consistent accent; native menus, dialogs, tooltips, and other platform widgets follow the theme as well.
-Added a one-click theme switch (sun/moon button at the top right of the tab bar), so light/dark no longer requires a trip through Settings.
-Added a "Quick actions" button to the tab bar that opens the command palette, plus workspace icons and the ST Explorer identity on the tab bar itself.
-Added a theme-aware icon set for navigation, search fields, and toolbar actions, drawn in code so icons stay crisp and follow the active theme and font size.
-The Library search box is larger, has a search icon and clear button, and explains what it searches ("Search by name, tags, creator, or notes...").
-Import is now the primary action on the Library toolbar; Find Duplicates, Refresh, and Settings are quieter secondary actions with icons.
-Card thumbnails are now framed cards with hover and selected states, a clear accent border for selection, themed placeholders, and a tooltip on the token badge.
-The Library detail pane is a clean panel: larger card name, secondary metadata, themed rating stars, pill-style tags, and a summary box.
-Empty searches and empty libraries now show a helpful empty state ("No matching characters" / "Build your character library") instead of blank space.
-Tag chips, filter chips, editor sections, group boxes, menus, sliders, scroll bars, and item views were all restyled for a consistent look in both themes.
-Checkbox and radio indicators now show a visible check mark / dot in both themes.
-Button roles are now consistent across the app: Import, Save, Send, New Character, Generate, Generate Full Book, Apply Result, and Add Images are primary; Delete and bulk-delete actions use a distinct danger style; toolbar helpers use a quieter secondary style.
-The shared character sidebar now uses compact rows (small portrait + name + token count), showing more cards with less scrolling.
-The Edit tab presents fields as card-like collapsible sections with chevrons and "Description · 29 tokens" style headers, plus a clearer page header and token line.
-The Generate tab now scrolls properly at smaller window sizes and highlights its main Generate/New Character actions.
-The Lorebooks tab has a card-style "Your collection" panel with a themed search box.
-Chat bubbles in the Test tab are now themed: assistant replies use the panel color and your messages use an accent tint; names, timestamps, action buttons, and attachment chips follow the theme.
-Rating stars, provider-capability warnings, prompt-template warnings, prompt previews, the duplicate scanner, statistics, sync dialogs, the character wizard, and other secondary dialogs now follow the active theme instead of hard-coded dark colors.
-Focus outlines are clearly visible across buttons, inputs, tabs, and menus for keyboard navigation.
-Secondary text (hints, metadata, status lines) uses one accessible muted color per theme instead of assorted hard-coded greys.

Fixes:
-Fixed changing the theme in Settings > App having no effect until the font size was also changed; a theme-only change now applies immediately.
-Fixed the SillyTavern status indicator not laying out its label correctly.
-Fixed the Library detail pane reserving large empty blocks for tag/summary sections with little or no content: empty tags are hidden and the summary box now fits its text.
-Fixed the card grid leaving too little room for the detail pane on smaller windows: below a desktop-width breakpoint the detail pane moves beside the grid and its action buttons wrap onto multiple rows.


v1.05

Objectives:
-The Objectives dialog has a Guide box: a small steer of your own (e.g. "{{char}} plays the role of a supervillain") that the Generate button, the before-first-reply auto-generation and the dynamic top-up all follow when proposing objectives. It supports {{char}} / {{user}} macros, is saved as a global Test setting, and shows up in the prompt-template preview.

v1.04

Objectives:
-Added Chat Objectives to the Test tab: goals the model works toward during a chat. The new "Objectives" toolbar button opens a manager where you can add, edit, and remove objectives, and uncheck one to leave it in the list but out of the prompt.
-The Objectives dialog has a Generate button with a "How many" box: it asks the model to propose that many objectives based on the character card (and your opening message once there is one).
-A checkbox in the Objectives dialog auto-generates objectives before the first message of a new chat is generated, so every fresh chat starts with goals without any extra clicks. It only fires when the chat has no objectives yet, and a failed or cancelled generation never blocks the reply.
-Objectives are saved per chat, and are sent as a "Chat objectives" block at the end of the system prompt, so the Context Inspector shows them and the token count includes them.
-Objectives can be marked as completed without removing them: a "Let the model mark objectives completed as the chat progresses" checkbox in the Objectives dialog adds one lightweight request after every reply that asks the model which active objectives the story has achieved. Completed objectives stay in the list (shown with a checkmark and strikethrough), no longer count as goals the model pursues, and ride in the prompt under an "already achieved" note so it does not re-pursue them. A new "Done" button completes or restores objectives by hand.
-Added a "Dynamic objectives" checkbox to the Objectives dialog: when it is on, the completion check runs after every reply, and whenever the active list drops below the "How many" target the model generates new objectives to fill it, grounded in the character card, the objectives the chat already has (completed ones included, so nothing is restated) and the recent conversation - so new goals follow the chat as it changes. Turning it on automatically enables the completion check, and if every objective is done the next reply refills the list directly.
-Both objectives prompt templates are now editable in Settings - Prompt Templates.

Prompts:
-Improved the default chat and Natural Writing prompts: replies are now steered toward a person in a scene with their own point of view, wants and boundaries, natural character-specific dialogue, continuity with established facts, meaningful scene development without forced twists, and selective concrete detail instead of generic assistant-like or padded prose.
-Rebuilt the Vary feature around 60 complete creative directions instead of isolated style cues. Each direction combines a dramatic choice (a want, hesitation, mistake, reveal or scene change) with a reply shape (dialogue balance, pace, paragraphing or ending), and directions are dealt in shuffled cycles so none repeats until the whole pool has been used.
-Vary now contrasts the previous reply's actual length, opening mode, paragraph count and ending, and asks for a clearly different structure and underlying action rather than the same template with different wording. Regeneration explicitly asks for a new take instead of a paraphrase.
-The full Vary direction (including the contrast and regeneration notes) is visible in the Context Inspector before it is sent, and the Vary checkbox tooltip names the next direction.
-Improved alternate-greeting generation so new greetings no longer copy the original's paragraph shape, rhythm, opening device or closing beat, and instead give the character an immediate want or consequential opening moment.
-Improved character generation and the Detailed/Poetic writing styles: personality fields now favor contradictions, motivations and speech patterns over trait lists, while detailed or poetic prose adds depth through precise, relevant detail without padding or excessive metaphors.
-Improved all generation prompts with explicit output contracts and richer task-specific guidance: tags, missing tags, summaries, alternate greetings, full character cards, field filling, wizard questions, memory summaries, objectives, objectives status, persistent attributes, expression classification, and lorebooks.
-Generation prompts now include valid JSON examples and clearer schema rules, so structured replies are less likely to include wrappers, trailing commas, omitted fields or placeholder text.
-Character-card generation now gives each field a distinct purpose, including concrete description details, behavior-driven personality, scene-generating scenarios, natural opening messages, useful example dialogue, and character-specific system/post-history instructions.
-Improved field filling so generated fields follow the existing card's facts, voice, tense and formatting instead of using generic templates.
-Improved tag generation with evidence-based, distinct and useful tags, plus better handling of duplicates and vague filler.
-Improved memory summaries to distinguish established events from dialogue, plans, attempts and uncertain beliefs, and to preserve the current situation and unresolved threads.
-Improved objective generation so goals are concrete, completable and grounded in the card and current story, while avoiding generic filler, plot resets and forced user choices.
-Improved persistent-attribute updates, expression classification and lorebook-entry generation with clearer state, tone and content rules.
-Rebuilt every nonblank built-in chat preset so each one has a distinct, usable behavior: Natural Chat, Simple/Detailed/Immersive Roleplay, Simple/Expert Assistant, Actor, Text Adventure, Creative/Realistic Writer, and Chain of Thought.
-Removed counterproductive preset instructions such as mandatory verbosity, indiscriminate sensory detail, forced complexity, and unsupported real-world expertise.
-Improved the writing-style choices so Detailed, Explicit, Concise, Poetic, Humorous, Dark, Romantic, Casual, Formal, Action-Packed and Mysterious each provide focused craft guidance without changing the required output format.
-Improved Impersonate and Continue mode instructions so their role exceptions are explicit, and so they preserve voice, formatting, continuity and user agency.
-Fixed the character-creation wizard sending escaped JSON braces and macros instead of the rendered card schema.
-Fixed doubled punctuation when a writing style was added to character generation.
-The Test settings checkbox is now labelled "Vary creative direction each turn" to reflect the stronger behavior.


v1.03

Changes:
-The Vary feature now rotates through 74 style directives instead of 16. They cover how a reply opens, sentence and paragraph rhythm, dialogue, inner thoughts, sensory detail, character voice, how a reply ends, and general writing-craft rules, so long chats keep getting fresh directions instead of cycling the same handful.
-The style directive is now sent as its own instruction block at the very end of the prompt (the position models follow best), right after the jailbreak, instead of being mixed into the jailbreak text.
-The Context Inspector now shows the directive as its own clearly labelled "Style cue (this reply)" block, so you can see exactly which directive the next reply will use.
-Hovering the "Vary" checkbox in the Test tab now shows the directive the next reply will use, so you can check what is coming without opening the Context Inspector.

Fixes:
-Fixed the Vary feature looking like it did nothing: the style directive was hidden inside the Context Inspector's Jailbreak block, and when no jailbreak was set, a confusing "Jailbreak" block appeared out of nowhere. The directive is now always shown as its own block.
-Fixed the token count under the chat showing slightly fewer tokens than the prompt really uses, because it was not counting the Vary style directive.


v1.02

Changes:
-Improved all prompts. They are now more succinct, contain examples of expected bahviour, inclide end-of-prompt reminders (where aplicable), better JSON rules, and other small improvements.
-Added a toggleable favorite star overlay to the card thumbnails.
-Moved the Generate tab between Lorebooks and Test.
-Reworked the scroll bars: wider with a recessed dark groove and a clearly contrasting pill that brightens on hover.
-Lorebooks tab: moved the Duplicate button onto its own row under New/Delete.

Fixes:
-Fixed the SillyTavern two-way sync ignoring all card changes: the library-wide scan was missing the link columns, so linked cards always looked unlinked and every change was skipped or shown as a harmless match. Push/Pull All, the sync dialog, and conflict detection now work as intended.
-Fixed Batch Edit silently clearing the favorite flag, resetting the token count to 0, downgrading V3 cards to "2.0" in the database, and overwriting the card's real talkativeness/favorite values in the PNG.
-Fixed selecting a card whose most recent chat could be listed but not loaded: the previous card's conversation stayed on screen and could then be saved into the new card's session.
-Fixed "New Chat" and "Import Chat" leaking the previous chat's memories and attributes into the new chat when the Memory dialog was open.
-Fixed lorebook entries with secondary keys ignoring their AND/OR/NOT logic (the Secondary Keys field in the book editor was having no effect).
-Fixed "constant" (always-on) lorebook entries never activating, so background world lore was missing from every prompt.
-Fixed lorebook keys containing {{user}}/{{char}} macros never triggering.
-Fixed SillyTavern regex keys ("/pattern/flags") being matched as literal text.
-Fixed lorebook entries from ST card exports losing their real injection position (at_depth, Author's Note slots) and depth for card-embedded books.
-Fixed the book editor silently deleting unmodelled entry fields (secondary_keys, constant, selective, priority, id, comment) on save, and ST lorebook imports/export losing the constant flag.
-Fixed the lorebook entry Move Up/Down buttons reordering the list visually without changing the order entries actually inject and export in.
-Fixed the gallery import Cancel button not cancelling: the import kept copying files after the dialog closed.
-Fixed fuzzy search failing with a database error when any card had a non-text tag value.
-Fixed Batch Edit "Append" with the Tags field destroying the existing tags instead of adding to them.
-Fixed bulk delete removing cards from the grid that failed to delete, and reporting more deletions than happened.
-Fixed enabling encryption leaving a "migration not finished" marker behind, which caused a false warning and a full re-encryption pass on every next startup.
-Fixed "Fetch Models" being able to crash the app when the settings dialog was closed during a slow fetch.
-Fixed API error messages showing as binary garbage when the server sent them compressed (most cloud endpoints), which also disabled the automatic chat-template retry.
-Fixed SillyTavern auto-detect looking in a wrong, CWD-dependent path instead of the root of each drive on Windows.
-Fixed a rare silent loss of uncommitted database changes on exit with encryption enabled: the database is no longer sealed while another connection blocks the WAL checkpoint.
-Fixed duplicating a card leaving the selection pointing at the original while the Edit/Delete actions acted on the copy.
-Fixed "Check Card" linting whatever card was last open in the editor instead of the selected card; it now also checks unsaved edits.
-Fixed the Del keyboard shortcut doing nothing when more than one card was selected; it now runs the bulk delete.
-Fixed private user notes being mangled by HTML preview mode and then saved in that mangled form.
-Fixed the Context Inspector counting the example dialogue twice (once in the system text, once as history) on the legacy placement, so the token totals were wrong.
-Fixed semantic search silently dropping cards whose embedding vectors came back in a different order than requested.
-Fixed AI-generated tags having text removed from their middle when it looked like a list marker ("star* wars" became "starwars").
-Fixed the main library search never finding tags containing quotes or backslashes.
-Fixed pulling a linked card whose Explorer source was a JSON file leaving an orphaned old file and thumbnail behind.
-Fixed lorebook generation results being applied to whichever book or entry was selected when the reply arrived, instead of the one they were generated for.
-Fixed switching the greeting while a reply was streaming silently discarding the rest of the stream; the picker is now blocked during generation.
-Fixed the VN expression sprite reflecting an older reply when replies arrived faster than the LLM tone classification; the newest reply is now queued and used.
-Fixed the token label under-counting the payload when the active prompt template carried its own post-history text.
-Fixed the startup database backup running on every single launch while encryption was enabled, discarding a good backup generation each time.
-Fixed a crash leaving a plaintext database snapshot file behind in the data folder that the encryption migration never picked up.
-Fixed a cancelled encryption migration marking itself finished while half the library was still unencrypted.
-Fixed the Doctor's "keep this data" registry being wipeable by a crash mid-write, which would have re-offered the user's protected data for deletion.
-Fixed a corrupted settings value of "nan" snapping a setting to its maximum instead of the default.
-Fixed a hand-edited chat file storing "false" as text re-enabling the Auto-Memory toggles.
-Fixed merging tags lower-casing the spelling of every untouched tag ("Sci-Fi" became "sci-fi").
-Fixed assigning an expression image whose name differed only in letter case deleting the just-written image on macOS.
-Fixed batch generation counting skipped cards (missing files) as errors in its summary.
-Fixed plugins listening for sync completion never hearing about lorebook sync runs.
-Fixed a crash mid-write destroying the portable config.toml overrides.
-Fixed encrypted backups accepting an oversized manifest.
-Fixed the gallery import progress bar never reaching 100%.
-Fixed the batch edit dialog leaking one hidden dialog window per use.
-Fixed API base URLs without a scheme ("localhost:1234/v1") failing with a schema error instead of working.
-Fixed the lorebook AI result keeping its "Generating..." placeholder as a permanent prefix.
-Fixed the rolling chat summary under-counting what the context window evicts when post-history instructions or a jailbreak were set, so messages could fall out of the prompt without being summarized.


v1.01
-Fixed Character ID False not found bug in favorites function.
-Added card filename obfuscation to the encryption function.


v1.0
-Initial release.
