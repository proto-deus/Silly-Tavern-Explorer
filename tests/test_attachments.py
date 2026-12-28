from __future__ import annotations

import base64
import io

from PIL import Image

from src.attachments import (
    is_image,
    is_text,
    prepare_attachment,
    prepare_image_attachment,
    prepare_text_attachment,
)


class TestClassification:
    def test_is_image(self):
        assert is_image('photo.png')
        assert is_image('x.JPG')
        assert is_image('a.webp')
        assert not is_image('notes.txt')

    def test_is_text(self):
        assert is_text('notes.txt')
        assert is_text('data.JSON')
        assert is_text('readme.md')
        assert not is_text('photo.png')


class TestPrepareTextAttachment:
    def test_reads_utf8(self, tmp_path):
        p = tmp_path / 'notes.txt'
        p.write_text('hello world', encoding='utf-8')
        att = prepare_text_attachment(p)
        assert att is not None
        assert att['kind'] == 'text'
        assert att['name'] == 'notes.txt'
        assert att['data'] == 'hello world'

    def test_replaces_invalid_bytes(self, tmp_path):
        p = tmp_path / 'notes.txt'
        p.write_bytes(b'abc\xffdef')
        att = prepare_text_attachment(p)
        assert att['data'].startswith('abc')
        assert 'def' in att['data']

    def test_truncates_long_content(self, tmp_path):
        p = tmp_path / 'big.txt'
        p.write_text('x' * 1000, encoding='utf-8')
        att = prepare_text_attachment(p, max_chars=100)
        assert att is not None
        assert len(att['data']) < 200
        assert 'truncated' in att['data']

    def test_missing_file_returns_none(self, tmp_path):
        assert prepare_text_attachment(tmp_path / 'nope.txt') is None


class TestPrepareImageAttachment:
    def test_downscales_and_encodes(self, tmp_path):
        p = tmp_path / 'photo.png'
        Image.new('RGB', (4000, 2000), (255, 0, 0)).save(p)
        att = prepare_image_attachment(p, max_dim=1024)
        assert att is not None
        assert att['kind'] == 'image'
        assert att['name'] == 'photo.png'
        assert att['mime'] == 'image/jpeg'

        raw = base64.b64decode(att['data'])
        with Image.open(io.BytesIO(raw)) as img:
            assert max(img.size) <= 1024

    def test_missing_file_returns_none(self, tmp_path):
        assert prepare_image_attachment(tmp_path / 'nope.png') is None


class TestPrepareAttachment:
    def test_dispatches_image(self, tmp_path):
        p = tmp_path / 'photo.png'
        Image.new('RGB', (10, 10), (0, 255, 0)).save(p)
        att = prepare_attachment(p)
        assert att is not None
        assert att['kind'] == 'image'

    def test_dispatches_text(self, tmp_path):
        p = tmp_path / 'notes.txt'
        p.write_text('hi', encoding='utf-8')
        att = prepare_attachment(p)
        assert att is not None
        assert att['kind'] == 'text'
