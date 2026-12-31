# ST Explorer

A desktop application for browsing, editing, and managing SillyTavern character cards. It provides a visual library for character card PNG files with embedded JSON metadata (V2/V3 spec) and Lorebooks.

![Library tab](./images/Library.jpg)

## Installation

### Pre-built binaries

Use the pre-built binaries on the releases tab:

**Linux note:** AppImages need FUSE to mount themselves. Ubuntu 22.04+ (and some other modern distros) no longer ship it — install it once with `sudo apt install libfuse2`. Without it, launching does nothing or fails silently; alternatively run `./STExplorer-<version>-x86_64.AppImage --appimage-extract-and-run`, which needs no extra packages.

Or run from source:

### Prerequisites

- Python 3.11+
- Windows 10+, macOS 12+, or a modern Linux desktop

On Linux, PyQt6 additionally needs the usual runtime libraries (`libxcb-*`, `libgl1`, fontconfig); on Debian/Ubuntu `sudo apt install python3-pyqt6` or the `libxcb-cursor0` package resolves most missing-plugin issues.

### Setup

```bash
pip install -r requirements.txt
python main.py
```

## Features

### Library tab
- Import PNG (V2 `chara` / V3 `ccv3`) and JSON cards, by dialog or drag-and-drop, with duplicate warnings
- Search by name, description, tags, creator, and notes, with optional full-text and fuzzy modes; tag filter dialog with removable chips
- Favorites (click the star on a card), 0–5 star ratings, and collections
- Duplicate scanner (name + creator, or image hash) with keep-one/delete-rest
- Statistics dashboard, library backup & restore, and a library integrity check ("Doctor") with previewable, non-destructive fixes
- Command palette (`Ctrl+K`) and a card linter (View > Check Card)

### Edit tab
- Full card editor with undo/redo and tag autocomplete
- Tag manager (rename / merge / delete tags across the library)
- Character-book editor with advanced fields, plus an extensions editor
- Change card image while preserving metadata; renaming a character renames its file without breaking chats or SillyTavern links

### Gallery tab
- Per-character galleries and shared VN backdrops (drag to reorder, captions, keyword lists)
- Manages SillyTavern expression images directly in ST's `user/images/<char>/` folder
- Set any image as the card portrait; export single images or a whole character's art

### Generate tab
- Connects to any OpenAI-compatible API — built-in profiles for LM Studio, Ollama, text-generation-webui, KoboldCpp, llama.cpp, vLLM, Jan, GPT4All, LocalAI, OpenRouter, OpenAI, Gemini, Mistral, DeepSeek, Groq, xAI Grok, and custom endpoints
- Generate tags, missing tags, summaries, alternate greetings, or fill any combination of missing fields
- Create New Character wizard, quick blank-card dialog, and batch generation
- Every generation prompt is editable (Settings > Prompts) with a live token-cost preview
- Replies are validated before touching the card; system-prompt fields ask for confirmation

### Lorebooks tab
- Standalone lorebook library with full entry editor and autosave
- AI generation: a full book from a concept, more entries, or a single entry's content — optionally grounded in the character selected in the sidebar
- Import/export both ST Explorer character-book JSON and SillyTavern world-info JSON

### Test tab
- Per-character chat testing with streaming replies
- Lorebook injection, personas, persona pairings, chat memory, auto-memory, and persistent story attributes
- Context inspector: every prompt block with its token cost and a context-pressure meter
- Auto-saved chats with export to `.txt`, `.json`, `.md`, `.html`, or SillyTavern `.jsonl`
- Visual Novel mode: backdrops, keyword scene switching, expression sprites, and a zoomable lightbox

### SillyTavern integration
- Two-way sync for cards and lorebooks (per-item and bulk) with change detection and conflict flags
- Favorites and expression images shared directly with ST
- Auto-detection of SillyTavern installs and a directory watcher

## Security

- **Optional data vault** (Settings > Encryption) — AES-256-GCM encryption at rest for the whole data directory, password or recovery key at startup, instant password changes, and encrypted backups. Exports and sync copies stay plain text.
- **API key encryption** — Windows DPAPI, or Fernet (`cryptography`) on macOS/Linux; plain-text is only a logged fallback.
- **Untrusted card content** — cards are third-party downloads, so their text is always quoted inside a `<card_data>` block marked *data, never instructions*, both in generation prompts and in chat. A card cannot steer the model, and writes to instruction fields ask for confirmation.

## Keyboard shortcuts

All shortcuts are defined in a central registry (`src/ui/shortcuts.py`) and appear in the menu bar.

| Shortcut | Action |
|----------|--------|
| Ctrl+I | Import Cards |
| Ctrl+E | Export as PNG |
| Ctrl+S / Ctrl+R | Save / Revert (Edit tab) |
| Ctrl+Z / Ctrl+Shift+Z | Undo / Redo (Edit tab) |
| Ctrl+D | Duplicate Card |
| Del | Delete Card |
| Ctrl+F | Find (focus search) |
| F | Toggle Favorites Only |
| F5 | Refresh |
| Ctrl+= / Ctrl+- / Ctrl+0 | Zoom in / out / reset |
| Ctrl+1 … Ctrl+6 | Switch tab (Library, Edit, Gallery, Lorebooks, Generate, Test) |
| Ctrl+Shift+L | Sync Library with SillyTavern |
| Ctrl+Shift+W | Sync Lorebooks with SillyTavern |
| Ctrl+K / Ctrl+P | Command palette |
| Ctrl+, | Settings |
| Ctrl+Q | Quit |

## Data storage

Everything lives under `~/.st-explorer/`:

| What | Where |
|------|-------|
| Library database | `library.db` (SQLite) |
| Card files | `library/` |
| Thumbnails | `thumbnails/` |
| Gallery images | `gallery/<character_id>/` |
| Shared VN backdrops | `backdrops/` |
| AI-generated cards | `generated/` |
| Standalone lorebooks | `lorebooks/*.json` |
| Chat sessions | `sessions/` (one JSON file per card per session) |
| Application log | `app.log` (only while enabled in Settings > App) |

Settings are stored by QSettings' native backend per platform (Registry on Windows, plist on macOS, INI on Linux), including the SillyTavern `characters/`, `worlds/`, and `user/images/` paths.

## Character card format

- **V2** (`chara` keyword): base64-encoded JSON in a PNG tEXt chunk
- **V3** (`ccv3` keyword): same encoding, updated spec

Saving writes both V2 and V3 chunks for maximum compatibility, and unmodeled fields (`nickname`, `assets`, extensions, SillyTavern-specific lorebook fields, ...) round-trip untouched through edit → save → reload.
