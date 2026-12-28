"""Tests for gallery storage and SillyTavern expression images."""
from __future__ import annotations

from pathlib import Path

import pytest
from PIL import Image

from src import gallery_store


@pytest.fixture
def image_file(tmp_path: Path) -> Path:
    path = tmp_path / 'portrait.png'
    Image.new('RGBA', (4, 4), (200, 10, 10, 255)).save(path, 'PNG')
    return path


@pytest.fixture
def other_image_file(tmp_path: Path) -> Path:
    path = tmp_path / 'other.png'
    Image.new('RGBA', (4, 4), (10, 200, 10, 255)).save(path, 'PNG')
    return path


class TestImageFilters:
    def test_supported_extensions(self):
        assert gallery_store.is_image_file('a.png')
        assert gallery_store.is_image_file('a.JPG')
        assert gallery_store.is_image_file('a.webp')
        assert not gallery_store.is_image_file('a.json')
        assert not gallery_store.is_image_file('a.txt')

    def test_sanitize_image_filename(self):
        assert gallery_store.sanitize_image_filename('a/b:c.png') == 'a_b_c.png'
        assert gallery_store.sanitize_image_filename('') == 'image.png'
        assert gallery_store.sanitize_image_filename('...') == 'image.png'

    def test_gallery_image_path_rejects_traversal(self):
        """Regression: Path('..').name == '..', so a '..' file name resolved
        to the gallery's *parent* directory."""
        p = gallery_store.gallery_image_path(7, '..')
        assert p == gallery_store.get_gallery_dir(7)
        assert gallery_store.gallery_image_path(7, '.') == gallery_store.get_gallery_dir(7)
        assert gallery_store.gallery_image_path(7, 'a/b.png').name == 'b.png'
        assert gallery_store.gallery_image_path(7, 'ok.png').name == 'ok.png'

    def test_expression_write_dir_rejects_traversal(self, tmp_path):
        with pytest.raises(ValueError):
            gallery_store.expression_write_dir(tmp_path, '..')
        with pytest.raises(ValueError):
            gallery_store.expression_write_dir(tmp_path, '.')

    def test_expression_stem_never_yields_dot_segments(self):
        for bad in ('..png', '.', '..'):
            stem = gallery_store.expression_stem_for(bad, '')
            assert stem not in ('', '.', '..')

    def test_content_hash_is_stable_and_distinct(self, image_file, other_image_file):
        h1 = gallery_store.content_hash(image_file.read_bytes())
        h2 = gallery_store.content_hash(image_file.read_bytes())
        h3 = gallery_store.content_hash(other_image_file.read_bytes())
        assert h1 == h2
        assert h1 != h3


class TestGalleryFiles:
    def test_import_and_delete(self, image_file):
        meta = gallery_store.import_gallery_image(7, image_file)
        path = gallery_store.gallery_image_path(7, meta['file_name'])
        assert path.is_file()
        assert meta['content_hash']
        assert gallery_store.delete_gallery_file(7, meta['file_name'])
        assert not path.exists()

    def test_import_rejects_non_images(self, tmp_path: Path):
        txt = tmp_path / 'notes.txt'
        txt.write_text('hello', encoding='utf-8')
        with pytest.raises(ValueError):
            gallery_store.import_gallery_image(7, txt)

    def test_import_keeps_both_files_when_content_differs(
        self, image_file, other_image_file,
    ):
        first = gallery_store.import_gallery_image(7, image_file)
        second = gallery_store.import_gallery_image(7, other_image_file)
        assert first['file_name'] != second['file_name']
        assert gallery_store.gallery_image_path(7, first['file_name']).is_file()
        assert gallery_store.gallery_image_path(7, second['file_name']).is_file()

    def test_unique_gallery_filename_avoids_collisions(self, image_file):
        gallery_store.import_gallery_image(7, image_file)
        again = gallery_store.import_gallery_image(7, image_file)
        assert again['file_name'] != 'portrait.png'

    def test_gallery_image_path_refuses_directory_escape(self):
        path = gallery_store.gallery_image_path(7, '../../evil.png')
        assert path.parent == gallery_store.get_gallery_dir(7)

    def test_delete_gallery_dir(self, image_file):
        gallery_store.import_gallery_image(7, image_file)
        raw_dir = gallery_store._base_data_dir() / 'gallery' / '7'
        assert raw_dir.is_dir()
        gallery_store.delete_gallery_dir(7)
        # Checked without get_gallery_dir(): it would recreate the folder.
        assert not raw_dir.exists()

    def test_migrate_gallery_files_moves_the_folder(self, image_file):
        gallery_store.import_gallery_image(7, image_file)
        old_dir = gallery_store._base_data_dir() / 'gallery' / '7'
        gallery_store.migrate_gallery_files(7, 8)
        assert not old_dir.exists()
        assert any(gallery_store.get_gallery_dir(8).iterdir())

    def test_migrate_gallery_files_merges_into_an_existing_target(
        self, image_file, other_image_file,
    ):
        gallery_store.import_gallery_image(7, image_file)
        gallery_store.import_gallery_image(8, other_image_file)
        before = {p.name for p in gallery_store.get_gallery_dir(8).iterdir()}
        gallery_store.migrate_gallery_files(7, 8)
        after = {p.name for p in gallery_store.get_gallery_dir(8).iterdir()}
        assert len(after) > len(before)

    def test_migrate_gallery_files_keeps_colliding_names(self, tmp_path: Path):
        """A name collision must merge, not destroy the source file.

        The old loop skipped colliding names and rmtree then deleted them.
        """
        old = gallery_store.get_gallery_dir(7)
        new = gallery_store.get_gallery_dir(8)
        old.mkdir(parents=True, exist_ok=True)
        new.mkdir(parents=True, exist_ok=True)
        (old / 'same.png').write_bytes(b'OLD-CONTENT')
        (old / 'other.png').write_bytes(b'OTHER')
        (new / 'same.png').write_bytes(b'NEW-CONTENT')
        try:
            gallery_store.migrate_gallery_files(7, 8)
            assert not old.exists()
            assert (new / 'same.png').read_bytes() == b'NEW-CONTENT'
            assert (new / 'other.png').read_bytes() == b'OTHER'
            merged = [p for p in new.iterdir() if p.name.startswith('same__')]
            assert len(merged) == 1
            assert merged[0].read_bytes() == b'OLD-CONTENT'
        finally:
            for directory in (old, new):
                for item in directory.glob('*'):
                    item.unlink(missing_ok=True)

    def test_migrate_gallery_files_reports_the_renames(self, tmp_path: Path):
        """The caller needs to know which file was renamed.

        The gallery row names the file: without the rename the row would
        point at the *other* card's image.
        """
        old = gallery_store.get_gallery_dir(7)
        new = gallery_store.get_gallery_dir(8)
        old.mkdir(parents=True, exist_ok=True)
        new.mkdir(parents=True, exist_ok=True)
        (old / 'same.png').write_bytes(b'OLD-CONTENT')
        (new / 'same.png').write_bytes(b'NEW-CONTENT')
        try:
            renames = gallery_store.migrate_gallery_files(7, 8)
            assert list(renames) == ['same.png']
            new_name = renames['same.png']
            assert new_name != 'same.png'
            assert (new / new_name).read_bytes() == b'OLD-CONTENT'
        finally:
            import shutil
            shutil.rmtree(new, ignore_errors=True)
            shutil.rmtree(old, ignore_errors=True)

    def test_export_gallery_file_writes_plaintext(self, image_file):
        meta = gallery_store.import_gallery_image(7, image_file)
        dest = Path(image_file.parent) / 'exported.png'
        assert gallery_store.export_gallery_file(7, meta['file_name'], dest)
        assert dest.read_bytes().startswith(b'\x89PNG')


class TestImportGalleryBytes:
    def test_round_trip_stores_the_bytes(self, image_file):
        data = image_file.read_bytes()
        meta = gallery_store.import_gallery_bytes(7, data, 'chat.png')
        path = gallery_store.gallery_image_path(7, meta['file_name'])
        assert path.read_bytes() == data
        assert meta['content_hash'] == gallery_store.content_hash(data)

    def test_name_without_an_image_extension_is_sniffed(self, image_file):
        data = image_file.read_bytes()
        meta = gallery_store.import_gallery_bytes(7, data, 'screenshot')
        assert meta['file_name'] == 'screenshot.png'

    def test_garbage_without_an_extension_is_rejected(self):
        with pytest.raises(ValueError):
            gallery_store.import_gallery_bytes(7, b'not an image', 'blob')

    def test_empty_data_is_rejected(self):
        with pytest.raises(ValueError):
            gallery_store.import_gallery_bytes(7, b'', 'x.png')

    def test_name_is_sanitised(self, image_file):
        data = image_file.read_bytes()
        meta = gallery_store.import_gallery_bytes(7, data, 'a/b:c.png')
        assert meta['file_name'] == 'a_b_c.png'

    def test_import_from_bytes_matches_import_from_file(self, image_file):
        from_file = gallery_store.import_gallery_image(7, image_file)
        from_bytes = gallery_store.import_gallery_bytes(
            7, image_file.read_bytes(), image_file.name,
        )
        assert from_file['content_hash'] == from_bytes['content_hash']
        assert from_file['file_name'] != from_bytes['file_name']


class TestExpressionPaths:
    def test_resolve_user_images_dir_is_the_characters_sibling(self):
        result = gallery_store.resolve_user_images_dir('/st/data/user/characters')
        assert result == Path('/st/data/user/user/images')

    def test_expression_stem_prefers_the_st_link(self):
        stem = gallery_store.expression_stem_for('Aria Vale.png', 'Something Else')
        assert stem == 'Aria Vale'

    def test_expression_stem_falls_back_to_the_card_name(self):
        stem = gallery_store.expression_stem_for(None, 'Aria: Vale?')
        assert stem == 'Aria Vale'

    def test_expression_images_dir_matches_case_insensitively(self, tmp_path: Path):
        (tmp_path / 'Aria Vale').mkdir()
        found = gallery_store.expression_images_dir(tmp_path, 'aria vale')
        assert found is not None
        assert found.name == 'Aria Vale'

    def test_expression_images_dir_returns_none_when_absent(self, tmp_path: Path):
        assert gallery_store.expression_images_dir(tmp_path, 'Nobody') is None

    def test_expression_write_dir_creates_the_folder(self, tmp_path: Path):
        directory = gallery_store.expression_write_dir(tmp_path, 'Aria')
        assert directory.is_dir()
        assert directory == tmp_path / 'Aria'


class TestExpressionImages:
    @pytest.fixture
    def exp_dir(self, tmp_path: Path) -> Path:
        directory = tmp_path / 'user' / 'images' / 'Aria'
        directory.mkdir(parents=True)
        return directory

    def test_write_creates_a_plain_named_image(self, exp_dir, image_file):
        written = gallery_store.write_expression_image(exp_dir, 'happy', image_file)
        assert written == exp_dir / 'happy.png'
        assert written.read_bytes().startswith(b'\x89PNG')

    def test_write_replaces_a_different_extension_for_the_same_slot(
        self, exp_dir, image_file,
    ):
        gallery_store.write_expression_image(exp_dir, 'happy', image_file)
        jpg_src = image_file.parent / 'portrait.jpg'
        Image.new('RGB', (4, 4), (9, 9, 9)).save(jpg_src, 'JPEG')
        gallery_store.write_expression_image(exp_dir, 'happy', jpg_src)
        names = [p.name for p in exp_dir.iterdir()]
        assert names.count('happy.jpg') == 1
        assert 'happy.png' not in names

    def test_write_rejects_empty_names(self, exp_dir, image_file):
        with pytest.raises(ValueError):
            gallery_store.write_expression_image(exp_dir, '///', image_file)

    def test_failed_replacement_keeps_the_previous_image(self, exp_dir, image_file):
        """Regression: the old image was unlinked BEFORE the copy, so a
        failing copy left the expression slot empty."""
        gallery_store.write_expression_image(exp_dir, 'happy', image_file)
        jpg_src = image_file.parent / 'portrait.jpg'
        Image.new('RGB', (4, 4), (9, 9, 9)).save(jpg_src, 'JPEG')

        from unittest.mock import patch
        with patch('src.gallery_store.vault.copy_out', side_effect=OSError('locked')):
            with pytest.raises(OSError):
                gallery_store.write_expression_image(exp_dir, 'happy', jpg_src)

        # The png is still there; nothing was destroyed.
        assert gallery_store.find_expression_file(exp_dir, 'happy') == exp_dir / 'happy.png'

    def test_list_expression_images_keys_are_lowercased(self, exp_dir, image_file):
        gallery_store.write_expression_image(exp_dir, 'Happy', image_file)
        found = gallery_store.list_expression_images(exp_dir)
        assert 'happy' in found

    def test_find_expression_file_matches_any_extension(self, exp_dir, image_file):
        gallery_store.write_expression_image(exp_dir, 'sad', image_file)
        assert gallery_store.find_expression_file(exp_dir, 'SAD') is not None

    def test_delete_expression_image(self, exp_dir, image_file):
        gallery_store.write_expression_image(exp_dir, 'angry', image_file)
        assert gallery_store.delete_expression_image(exp_dir, 'angry')
        assert not gallery_store.find_expression_file(exp_dir, 'angry')

    def test_delete_expression_image_missing_is_false(self, exp_dir):
        assert not gallery_store.delete_expression_image(exp_dir, 'nope')


class TestAssetHelpers:
    def test_asset_description(self):
        text = gallery_store.asset_description(
            {'type': 'gallery', 'name': 'Default', 'ext': 'png'},
        )
        assert 'gallery' in text
        assert 'Default.png' in text

    def test_resolve_asset_path_next_to_the_card(self, tmp_path: Path, image_file):
        assets = tmp_path / 'assets'
        assets.mkdir()
        target = assets / 'extra.png'
        target.write_bytes(image_file.read_bytes())
        entry = {'type': 'gallery', 'uri': 'assets/extra.png',
                 'name': 'Extra', 'ext': 'png'}
        assert gallery_store.resolve_asset_path(entry, tmp_path) == target

    def test_resolve_asset_path_falls_back_to_the_named_file(
        self, tmp_path: Path, image_file,
    ):
        target = tmp_path / 'extra.png'
        target.write_bytes(image_file.read_bytes())
        entry = {'type': 'gallery', 'uri': 'missing/here.png',
                 'name': 'extra', 'ext': 'png'}
        assert gallery_store.resolve_asset_path(entry, tmp_path) == target

    def test_resolve_asset_path_returns_none_when_unresolvable(self, tmp_path):
        entry = {'type': 'gallery', 'uri': 'assets/gone.png',
                 'name': 'gone', 'ext': 'png'}
        assert gallery_store.resolve_asset_path(entry, tmp_path) is None


class TestVaultPolicy:
    """Gallery files are sealed; ST expression files stay plain."""

    def test_gallery_import_seals_the_file(self, tmp_path: Path, image_file: Path):
        from src import vault
        from src.vault import Vault, is_encrypted_blob
        v = Vault(root=tmp_path)
        vault.set_vault(v)
        v.enable('hunter22')
        try:
            meta = gallery_store.import_gallery_image(7, image_file)
            stored = gallery_store.gallery_image_path(7, meta['file_name'])
            assert is_encrypted_blob(stored.read_bytes())
            # Still readable through the transparent API.
            assert vault.read_bytes(stored).startswith(b'\x89PNG')
        finally:
            vault.set_vault(None)

    def test_expression_write_is_plaintext(
        self, tmp_path: Path, image_file: Path,
    ):
        from src import vault
        from src.vault import Vault, is_encrypted_blob
        v = Vault(root=tmp_path)
        vault.set_vault(v)
        v.enable('hunter22')
        try:
            exp_dir = tmp_path / 'st' / 'user' / 'images' / 'Aria'
            written = gallery_store.write_expression_image(
                exp_dir, 'happy', image_file,
            )
            # SillyTavern reads these without our key: never sealed.
            assert not is_encrypted_blob(written.read_bytes())
            assert written.read_bytes().startswith(b'\x89PNG')
        finally:
            vault.set_vault(None)

    def test_expression_copy_from_sealed_gallery_decrypts(
        self, tmp_path: Path, image_file: Path,
    ):
        from src import vault
        from src.vault import Vault, is_encrypted_blob
        v = Vault(root=tmp_path)
        vault.set_vault(v)
        v.enable('hunter22')
        try:
            meta = gallery_store.import_gallery_image(7, image_file)
            stored = gallery_store.gallery_image_path(7, meta['file_name'])
            assert is_encrypted_blob(stored.read_bytes())
            exp_dir = tmp_path / 'st' / 'user' / 'images' / 'Aria'
            written = gallery_store.write_expression_image(
                exp_dir, 'happy', stored,
            )
            assert not is_encrypted_blob(written.read_bytes())
            assert written.read_bytes().startswith(b'\x89PNG')
        finally:
            vault.set_vault(None)

    def test_export_gallery_file_is_plaintext(self, tmp_path: Path, image_file: Path):
        from src import vault
        from src.vault import Vault, is_encrypted_blob
        v = Vault(root=tmp_path)
        vault.set_vault(v)
        v.enable('hunter22')
        try:
            meta = gallery_store.import_gallery_image(7, image_file)
            dest = tmp_path / 'exported.png'
            assert gallery_store.export_gallery_file(7, meta['file_name'], dest)
            assert not is_encrypted_blob(dest.read_bytes())
        finally:
            vault.set_vault(None)
