"""Tests for tool-name suggestions when a called name is not registered."""

from open_webui.utils.tool_names import suggest_tool_names


def _mcp(resolved: str, raw: str | None = None) -> dict:
    tool = {'type': 'mcp', 'spec': {'name': resolved}}
    if raw is not None:
        tool['raw_name'] = raw
    return tool


TOOLS = {
    'mediawiki-mcp_embeddable-describe-entity-type': _mcp(
        'mediawiki-mcp_embeddable-describe-entity-type',
        'embeddable-describe-entity-type',
    ),
    'mediawiki-mcp_wikibase-search-entities': _mcp(
        'mediawiki-mcp_wikibase-search-entities', 'wikibase-search-entities'
    ),
    'mediawiki-mcp_get-page': _mcp('mediawiki-mcp_get-page', 'get-page'),
    'execute_code': {'type': 'builtin', 'spec': {'name': 'execute_code'}},
}


def test_bare_name_maps_to_its_prefixed_key():
    assert suggest_tool_names('embeddable-describe-entity-type', TOOLS) == [
        'mediawiki-mcp_embeddable-describe-entity-type'
    ]


def test_typo_suggests_the_closest_tool():
    assert suggest_tool_names('embeddable-describ-entity-type', TOOLS) == [
        'mediawiki-mcp_embeddable-describe-entity-type'
    ]


def test_raw_name_shared_by_two_connections_returns_both():
    tools = {
        'paper-search_search_papers': _mcp('paper-search_search_papers', 'search_papers'),
        'paper-search-scihub_search_papers': _mcp('paper-search-scihub_search_papers', 'search_papers'),
    }
    assert suggest_tool_names('search_papers', tools) == [
        'paper-search-scihub_search_papers',
        'paper-search_search_papers',
    ]


def test_case_insensitive_exact_match():
    assert suggest_tool_names('Execute_Code', TOOLS) == ['execute_code']


def test_no_close_match_returns_empty():
    assert suggest_tool_names('completely-unrelated-name', TOOLS) == []


def test_empty_inputs():
    assert suggest_tool_names('', TOOLS) == []
    assert suggest_tool_names('anything', {}) == []


def test_limit_caps_the_suggestions():
    tools = {f'mediawiki-mcp_tool-{index}': _mcp(f'mediawiki-mcp_tool-{index}', f'tool-{index}') for index in range(10)}
    assert len(suggest_tool_names('tool', tools, limit=2)) == 2
