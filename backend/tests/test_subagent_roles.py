import pytest

from open_webui.utils.subagent_roles import (
    AGENT_TAG,
    DEFAULT_CONTACT_ALLOWANCE,
    add_agents_to_tool_spec,
    agent_tool_ids,
    is_agent_model,
    needs_quota_approval,
    parse_decision,
    quota_question,
    subagent_session_prompt,
    summon_question,
    tag_names,
)


def test_subagent_session_prompt_is_empty_without_delegation():
    assert subagent_session_prompt(None) == ''
    assert subagent_session_prompt({}) == ''
    assert subagent_session_prompt({'status': 'orphaned', 'agent': 'veramiko-plotter'}) == ''
    assert subagent_session_prompt({'status': 'cancelled', 'agent': 'veramiko-plotter'}) == ''


def test_subagent_session_prompt_names_agent_parent_and_tools():
    prompt = subagent_session_prompt(
        {
            'id': 'deleg_abc123',
            'agent': 'veramiko-plotter',
            'agent_name': 'Veramiko Plotter',
            'parent_run': {'model_id': 'veramiko-librarian'},
        }
    )
    assert 'Veramiko Plotter' in prompt
    assert 'veramiko-librarian' in prompt
    assert 'deleg_abc123' in prompt
    assert 'contact_parent' in prompt
    assert 'signal_completion_to_parent' in prompt
    # A subagent may delegate further; the restriction must not reappear.
    assert 'Do not delegate further' not in prompt


def test_tag_names_accepts_strings_and_dicts():
    assert tag_names(['Subagent', {'name': 'Other'}]) == [AGENT_TAG, 'other']


def test_agent_model_requires_custom_model_and_tag():
    assert AGENT_TAG == 'subagent'
    assert is_agent_model({'tags': [{'name': AGENT_TAG}]}, 'deepseek-flash')
    assert not is_agent_model({'tags': [{'name': AGENT_TAG}]}, None)
    assert not is_agent_model({'tags': [{'name': 'other'}]}, 'deepseek-flash')
    assert not is_agent_model(None, 'deepseek-flash')
    # hard rename: the old tag is no longer accepted
    assert not is_agent_model({'tags': [{'name': 'veramiko-agent'}]}, 'deepseek-flash')


def test_agent_tool_ids_reads_meta():
    assert agent_tool_ids({'toolIds': ['server:mcp:a', None, 'server:mcp:b']}) == [
        'server:mcp:a',
        'server:mcp:b',
    ]
    assert agent_tool_ids(None) == []


def test_add_agents_to_tool_spec_lists_ids_and_descriptions():
    spec = {
        'description': 'Delegate focused work.',
        'parameters': {'properties': {'agent': {'description': 'old'}}},
    }
    agents = [
        {'id': 'veramiko-plotter', 'name': 'Plotter', 'description': 'Draws plots.'},
        {'id': 'veramiko-statistician', 'name': 'Statistician', 'description': ''},
    ]
    add_agents_to_tool_spec(spec, agents)
    assert 'Available subagents' in spec['description']
    assert '`veramiko-plotter` — Draws plots.' in spec['description']
    assert '`veramiko-statistician`' in spec['description']
    assert 'veramiko-plotter, veramiko-statistician' in spec['parameters']['properties']['agent']['description']


def test_add_agents_to_tool_spec_is_a_noop_without_agents():
    spec = {'description': 'Delegate focused work.', 'parameters': {'properties': {'agent': {'description': 'old'}}}}
    add_agents_to_tool_spec(spec, [])
    assert spec['description'] == 'Delegate focused work.'
    assert spec['parameters']['properties']['agent']['description'] == 'old'


def test_quota_allows_first_allowance_contacts():
    assert DEFAULT_CONTACT_ALLOWANCE == 5
    assert not needs_quota_approval(4, 5)
    assert needs_quota_approval(5, 5)  # the 6th contact asks


@pytest.mark.parametrize(
    'answer, expected',
    [
        ({'value': 'approve'}, ('approve', 5, '')),
        ({'value': 'approve:5'}, ('approve', 5, '')),
        ({'value': 'approve:custom', 'text': '12'}, ('approve', 12, '')),
        ({'value': 'approve:custom', 'text': '0'}, ('invalid', 0, '0')),
        ({'value': 'approve:custom', 'text': 'x'}, ('invalid', 0, 'x')),
        ({'value': 'reject', 'text': 'Use the 2019 series.'}, ('reject', 0, 'Use the 2019 series.')),
        ({}, ('reject', 0, '')),
    ],
)
def test_parse_decision(answer, expected):
    assert parse_decision({'quota': answer}, 'quota') == expected


def test_quota_question_has_exact_options_and_placeholder():
    question = quota_question('Veramiko Statistician', 5)
    assert [option['value'] for option in question['options']] == [
        'approve:5',
        'approve:custom',
        'reject',
    ]
    placeholders = {block['placeholder'] for block in question['free_text']}
    assert 'Tell me what to do differently:' in placeholders
    assert 'Number of additional contacts' in placeholders


def test_summon_question_has_reject_correction():
    question = summon_question('Veramiko Statistician', 'Extract table 1')
    assert [option['value'] for option in question['options']] == ['approve', 'reject']
    assert question['free_text'][0]['placeholder'] == 'Tell me what to do differently:'
