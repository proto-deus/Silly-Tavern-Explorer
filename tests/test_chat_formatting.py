from __future__ import annotations

from src.chat_formatting import extract_image_urls, format_chat_message


class TestFormatChatMessage:
    def test_plain_text_escaped(self):
        result = format_chat_message('<b>hi</b>')
        assert '&lt;b&gt;' in result
        assert '<b>' not in result.replace('&lt;b&gt;', '')

    def test_dialogue_colored(self):
        result = format_chat_message('He said "hello" to me.')
        assert 'color:#9ad8ff' in result
        assert '&quot;hello&quot;' in result

    def test_action_colored(self):
        result = format_chat_message('*waves hello*')
        assert 'color:#e0a060' in result
        assert '<i>' in result
        assert '*' not in result

    def test_emphasis_colored(self):
        result = format_chat_message('I _really_ mean it.')
        assert 'color:#9be8a0' in result
        assert '_' not in result

    def test_bold_markers_hidden(self):
        result = format_chat_message('that was **amazing**.')
        assert '<b>' in result
        assert 'color:#e0a060' in result
        assert '*' not in result
        assert 'amazing' in result

    def test_double_underscore_markers_hidden(self):
        result = format_chat_message('that was __wild__.')
        assert '<b>' in result
        assert 'color:#9be8a0' in result
        assert '_' not in result
        assert 'wild' in result

    def test_double_markers_beat_single_markers(self):
        result = format_chat_message('**bold** and __strong__')
        assert '*' not in result
        assert '_' not in result
        assert 'color:#e0a060' in result
        assert 'color:#9be8a0' in result

    def test_dialogue_quotes_kept_but_markers_hidden(self):
        result = format_chat_message('"Really?" she said, **stunned**.')
        assert '&quot;Really?&quot;' in result
        assert '*' not in result

    def test_custom_colors(self):
        result = format_chat_message(
            '"a" *b* _c_ **d** __e__',
            dialogue_color='#111111',
            action_color='#222222',
            emphasis_color='#333333',
        )
        assert '#111111' in result
        assert '#222222' in result
        assert '#333333' in result
        assert '*' not in result
        assert '_' not in result

    def test_newlines_to_br(self):
        result = format_chat_message('line1\nline2')
        assert 'line1<br>line2' in result

    def test_empty(self):
        assert format_chat_message('') == ''

    def test_underscore_does_not_match_within_word(self):
        result = format_chat_message('snake_case stays plain')
        assert 'snake_case' in result
        assert 'color:#9be8a0' not in result

    def test_multiple_styles(self):
        result = format_chat_message('"quote" and *action* and _emphasis_')
        assert 'color:#9ad8ff' in result
        assert 'color:#e0a060' in result
        assert 'color:#9be8a0' in result
        assert '*' not in result
        assert '_' not in result
        assert '&quot;quote&quot;' in result


class TestExtractImageUrls:
    def test_empty(self):
        assert extract_image_urls('') == []
        assert extract_image_urls('no urls here') == []

    def test_markdown_image(self):
        text = 'Look at this ![pic](https://example.com/a.png)'
        assert extract_image_urls(text) == ['https://example.com/a.png']

    def test_markdown_image_with_alt(self):
        text = '![a cool image](https://example.com/b.jpg)'
        assert extract_image_urls(text) == ['https://example.com/b.jpg']

    def test_html_image(self):
        text = '<img src="https://example.com/c.gif" alt="x">'
        assert extract_image_urls(text) == ['https://example.com/c.gif']

    def test_bare_image_url(self):
        text = 'check https://example.com/photo.webp now'
        assert extract_image_urls(text) == ['https://example.com/photo.webp']

    def test_bare_non_image_url_ignored(self):
        text = 'visit https://example.com/page'
        assert extract_image_urls(text) == []

    def test_trailing_punctuation_stripped(self):
        text = 'see https://example.com/x.png.'
        assert extract_image_urls(text) == ['https://example.com/x.png']

    def test_query_string_image(self):
        text = 'https://example.com/x.png?width=100'
        assert extract_image_urls(text) == ['https://example.com/x.png?width=100']

    def test_deduplicates(self):
        text = '![a](https://e.com/a.png) and https://e.com/a.png'
        assert extract_image_urls(text) == ['https://e.com/a.png']

    def test_non_http_ignored(self):
        text = '![a](file:///local/a.png) and data:image/png;base64,xyz'
        assert extract_image_urls(text) == []

