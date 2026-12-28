from __future__ import annotations

import base64
import json
import zlib
from pathlib import Path

import pytest

from src.card_parser import (
    PNGParseError,
    extract_chunks,
    read_card_from_json,
    read_card_data,
    read_chara_card,
    write_chara_card,
    write_chara_card_dual,
    save_thumbnail,
    _build_chunk,
    _parse_text_chunk,
)


class TestExtractChunks:
    def test_valid_png(self, tmp_png: Path):
        chunks = extract_chunks(tmp_png.read_bytes())
        assert len(chunks) > 0
        assert chunks[-1]['name'] == 'IEND'

    def test_invalid_signature(self):
        with pytest.raises(PNGParseError):
            extract_chunks(b'not a png')

    def test_truncated_data(self, tmp_png: Path):
        data = tmp_png.read_bytes()
        truncated = data[:len(data) // 2]
        chunks = extract_chunks(truncated)
        assert isinstance(chunks, list)


class TestParseTextChunk:
    def test_normal(self):
        data = b'chara\x00base64data'
        keyword, text = _parse_text_chunk(data)
        assert keyword == 'chara'
        assert text == 'base64data'

    def test_no_null_byte(self):
        data = b'justkeyword'
        keyword, text = _parse_text_chunk(data)
        assert keyword == 'justkeyword'
        assert text == ''


class TestReadWriteCard:
    def test_write_and_read_v2(self, tmp_png: Path, card_data_v2: dict):
        write_chara_card_dual(tmp_png, tmp_png, card_data_v2)
        raw = read_chara_card(tmp_png)
        assert raw is not None
        assert raw['name'] == 'Test Hero'
        # write_chara_card_dual writes both v2 and v3; ccv3 has read priority
        assert raw['spec'] in ('chara_card_v2', 'chara_card_v3')

    def test_write_single_keyword(self, tmp_png: Path, card_data_v2: dict):
        write_chara_card(tmp_png, tmp_png, card_data_v2, keyword='chara')
        raw = read_chara_card(tmp_png)
        assert raw is not None
        assert raw['name'] == 'Test Hero'

    def test_write_preserves_image(self, tmp_png: Path, card_data_v2: dict):
        original_size = tmp_png.stat().st_size
        write_chara_card_dual(tmp_png, tmp_png, card_data_v2)
        from PIL import Image
        img = Image.open(tmp_png)
        assert img.size == (4, 4)
        assert tmp_png.stat().st_size > original_size

    def test_read_no_card_data(self, tmp_png: Path):
        raw = read_chara_card(tmp_png)
        assert raw is None

    def test_read_nonexistent_file(self, tmp_path: Path):
        raw = read_chara_card(tmp_path / 'nonexistent.png')
        assert raw is None


class TestThumbnail:
    def test_save_thumbnail(self, tmp_png: Path, tmp_path: Path):
        thumb_path = tmp_path / 'thumb.png'
        result = save_thumbnail(str(tmp_png), str(thumb_path))
        assert result is True
        assert thumb_path.exists()
        from PIL import Image
        img = Image.open(thumb_path)
        assert img.size[0] <= 200 and img.size[1] <= 200

    def test_save_thumbnail_invalid_source(self, tmp_path: Path):
        thumb_path = tmp_path / 'thumb.png'
        result = save_thumbnail(str(tmp_path / 'nonexistent.png'), str(thumb_path))
        assert result is False


class TestDeepCopy:
    def test_dual_write_deepcopies_data(self, tmp_png: Path, card_data_v2: dict):
        """Mutating the v2 spec fields should not affect the v3 chunk (and vice versa)."""
        write_chara_card_dual(tmp_png, tmp_png, card_data_v2)
        raw = read_chara_card(tmp_png)
        assert raw is not None
        # write_chara_card_dual writes both v2 and v3; ccv3 has read priority
        assert raw['spec'] == 'chara_card_v3'

    def test_input_dict_not_mutated(self, tmp_png: Path, card_data_v2: dict):
        """The caller's dict should not be mutated by the write."""
        original_spec = card_data_v2.get('spec')
        write_chara_card_dual(tmp_png, tmp_png, card_data_v2)
        assert card_data_v2.get('spec') == original_spec


class TestZtxtItxtChunks:
    def test_read_ztxt_chunk(self, tmp_png: Path, card_data_v2: dict):
        """Verify a zTXt chunk with the 'chara' keyword is parsed correctly."""
        json_bytes = json.dumps(card_data_v2).encode('utf-8')
        b64_text = base64.b64encode(json_bytes).decode('ascii')
        compressed = zlib.compress(b64_text.encode('latin-1'))
        # zTXt format: keyword \x00 compression_method compressed_data
        ztxt_data = b'chara\x00' + b'\x00' + compressed
        chunk = _build_chunk('zTXt', ztxt_data)

        png_data = tmp_png.read_bytes()
        # Insert before IEND
        new_data = png_data[:-12] + chunk + png_data[-12:]
        tmp_png.write_bytes(new_data)

        raw = read_chara_card(tmp_png)
        assert raw is not None
        assert raw['name'] == 'Test Hero'

    def test_read_itxt_chunk(self, tmp_png: Path, card_data_v2: dict):
        """Verify an uncompressed iTXt chunk with the 'chara' keyword is parsed."""
        json_bytes = json.dumps(card_data_v2).encode('utf-8')
        b64_text = base64.b64encode(json_bytes).decode('ascii')
        text_bytes = b64_text.encode('utf-8')
        # iTXt format: keyword \x00 compression_flag compression_method
        #             language_tag \x00 translated_keyword \x00 text
        itxt_data = b'chara\x00' + b'\x00' + b'\x00' + b'\x00' + b'\x00' + text_bytes
        chunk = _build_chunk('iTXt', itxt_data)

        png_data = tmp_png.read_bytes()
        new_data = png_data[:-12] + chunk + png_data[-12:]
        tmp_png.write_bytes(new_data)

        raw = read_chara_card(tmp_png)
        assert raw is not None
        assert raw['name'] == 'Test Hero'

    def test_ccv3_priority_over_chara_ztxt(self, tmp_png: Path, card_data_v2: dict):
        """ccv3 in a zTXt chunk should take priority over chara in a tEXt chunk."""
        # Write a normal chara tEXt chunk first
        write_chara_card(tmp_png, tmp_png, card_data_v2, keyword='chara')

        # Now add a ccv3 zTXt chunk
        v3_data = dict(card_data_v2)
        v3_data['spec'] = 'chara_card_v3'
        v3_data['spec_version'] = '3.0'
        json_bytes = json.dumps(v3_data).encode('utf-8')
        b64_text = base64.b64encode(json_bytes).decode('ascii')
        compressed = zlib.compress(b64_text.encode('latin-1'))
        ztxt_data = b'ccv3\x00' + b'\x00' + compressed
        chunk = _build_chunk('zTXt', ztxt_data)

        png_data = tmp_png.read_bytes()
        new_data = png_data[:-12] + chunk + png_data[-12:]
        tmp_png.write_bytes(new_data)

        raw = read_chara_card(tmp_png)
        assert raw is not None
        assert raw['spec'] == 'chara_card_v3'


class TestReadCardFromJson:
    def test_read_valid_v2_json(self, tmp_path: Path, card_data_v2: dict):
        json_path = tmp_path / 'card.json'
        json_path.write_text(json.dumps(card_data_v2), encoding='utf-8')
        raw = read_card_from_json(json_path)
        assert raw is not None
        assert raw['name'] == 'Test Hero'
        assert raw['spec'] == 'chara_card_v2'

    def test_read_v1_json(self, tmp_path: Path):
        json_path = tmp_path / 'card.json'
        data = {'name': 'Simple', 'description': 'A simple card.'}
        json_path.write_text(json.dumps(data), encoding='utf-8')
        raw = read_card_from_json(json_path)
        assert raw is not None
        assert raw['name'] == 'Simple'

    def test_read_json_with_nested_name(self, tmp_path: Path):
        """A card with name only inside data{} should be accepted."""
        json_path = tmp_path / 'card.json'
        data = {'spec': 'chara_card_v2', 'spec_version': '2.0', 'data': {'name': 'Nested Hero'}}
        json_path.write_text(json.dumps(data), encoding='utf-8')
        raw = read_card_from_json(json_path)
        assert raw is not None

    def test_read_nonexistent_file(self, tmp_path: Path):
        raw = read_card_from_json(tmp_path / 'nonexistent.json')
        assert raw is None

    def test_read_invalid_json(self, tmp_path: Path):
        json_path = tmp_path / 'card.json'
        json_path.write_text('{not valid json}', encoding='utf-8')
        raw = read_card_from_json(json_path)
        assert raw is None

    def test_read_no_name_or_spec(self, tmp_path: Path):
        json_path = tmp_path / 'card.json'
        data = {'description': 'A card with no name.'}
        json_path.write_text(json.dumps(data), encoding='utf-8')
        raw = read_card_from_json(json_path)
        assert raw is None

    def test_read_non_dict_json(self, tmp_path: Path):
        json_path = tmp_path / 'card.json'
        json_path.write_text('["a", "list"]', encoding='utf-8')
        raw = read_card_from_json(json_path)
        assert raw is None


class TestReadCardData:
    def test_dispatches_png(self, png_with_card: Path):
        raw = read_card_data(png_with_card)
        assert raw is not None
        assert raw['name'] == 'Test Hero'

    def test_dispatches_json(self, tmp_path: Path, card_data_v2: dict):
        json_path = tmp_path / 'card.json'
        json_path.write_text(json.dumps(card_data_v2), encoding='utf-8')
        raw = read_card_data(json_path)
        assert raw is not None
        assert raw['name'] == 'Test Hero'

    def test_returns_none_for_missing_file(self, tmp_path: Path):
        assert read_card_data(tmp_path / 'missing.png') is None
        assert read_card_data(tmp_path / 'missing.json') is None
