"""Fix library card file names that no longer match their character name.

Cards renamed before the rename-on-save feature keep their old file names.
This one-shot migration renames every card file (and its thumbnail) to the
standard convention ``{sanitized name}_{8-hex id}{ext}`` and updates the
database in place. Card ids, SillyTavern links, chat sessions and sync
state are untouched.

Close ST Explorer before applying. Run:

    python scripts/fix_card_filenames.py           # preview only (dry run)
    python scripts/fix_card_filenames.py --apply   # perform the renames

The database defaults to ``<ST_EXPLORER_HOME or ~/.st-explorer>/library.db``
(same resolution as the app) and can be overridden with ``--db``. A
``.pre-fix-names.bak`` copy of the database is written before applying.
"""
from __future__ import annotations

import argparse
import re
import shutil
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from src.app_paths import data_dir
from src.database import (
    LibraryDatabase,
    filename_matches_name,
    sanitize_filename,
)


def planned_name(source: str, name: str) -> str:
    """Best-effort preview of the target file name for a card.

    Mirrors the DB rename logic: the existing 8-hex suffix is preserved
    when present, otherwise a fresh one is generated at apply time.
    """
    p = Path(source)
    match = re.search(r'_([0-9a-f]{8})$', p.stem)
    suffix = match.group(1) if match else 'xxxxxxxx'
    return f"{sanitize_filename(name)}_{suffix}{p.suffix}"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description='Rename library card files to match their character names.',
    )
    parser.add_argument(
        '--apply', action='store_true',
        help='perform the renames (default: preview only)',
    )
    parser.add_argument(
        '--db', type=Path, default=None,
        help='path to library.db (default: <data dir>/library.db)',
    )
    args = parser.parse_args(argv)

    db_path = args.db if args.db else data_dir() / 'library.db'
    if not db_path.exists():
        print(f'Database not found: {db_path}')
        return 1

    db = LibraryDatabase(str(db_path))
    rows = db.get_all()

    renameable: list[dict] = []
    conformed = 0
    skipped: list[tuple[int, str, str]] = []
    for row in rows:
        name = row.get('name') or ''
        source = row.get('source_path') or ''
        if not source or not Path(source).exists():
            skipped.append((row['id'], name, 'source file missing'))
        elif filename_matches_name(source, name):
            conformed += 1
        else:
            renameable.append(row)

    print(f'Library: {db_path}')
    print(
        f'Cards:   {len(rows)} total, {len(renameable)} to rename, '
        f'{conformed} already conforming, {len(skipped)} skipped'
    )

    if skipped:
        print('\nSkipped (source file missing):')
        for char_id, name, reason in skipped:
            print(f'  [{char_id}] {name} — {reason}')

    if not renameable:
        print('\nNothing to do.')
        return 0

    print('\nPlanned renames:')
    for row in renameable:
        source = row['source_path']
        print(f'  [{row["id"]}] {Path(source).name}  ->  {planned_name(source, row["name"])}')

    if not args.apply:
        print('\nDry run only — rerun with --apply to perform the renames.')
        return 0

    print('\nApplying (make sure ST Explorer is closed)...')
    backup = db_path.with_suffix(db_path.suffix + '.pre-fix-names.bak')
    shutil.copy2(db_path, backup)
    print(f'Database backup written to {backup}\n')

    done = 0
    failed = 0
    for row in renameable:
        try:
            if db.rename_card_files(row['id']):
                done += 1
            else:
                failed += 1
                print(f'  [{row["id"]}] no rename performed (unexpected)')
        except OSError as e:
            failed += 1
            print(f'  [{row["id"]}] FAILED: {e}')

    print(f'Renamed {done} card(s); {failed} problem(s).')
    return 0 if failed == 0 else 1


if __name__ == '__main__':
    raise SystemExit(main())
