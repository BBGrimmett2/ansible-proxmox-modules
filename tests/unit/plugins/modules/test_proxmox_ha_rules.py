# -*- coding: utf-8 -*-
# Copyright: (c) 2026, sfulmer
# GNU General Public License v3.0+ (see COPYING or https://www.gnu.org/licenses/gpl-3.0.txt)

from __future__ import absolute_import, division, print_function
__metaclass__ = type

"""Tests for HA rules (PVE 9) and the PVE 9 behaviour of the HA group/resource modules."""

import importlib
import json
from unittest.mock import MagicMock

import pytest

from tests.unit.conftest import set_module_args

PKG = 'ansible_collections.stevefulme1.proxmox.plugins.modules.'

# Exact errors from pve-ha-manager once HA groups have been migrated to rules.
GROUPS_INDEX_ERR = ('500 Internal Server Error: cannot index groups: '
                    'ha groups have been migrated to rules')
RESOURCE_GROUP_ERR = ("500 Internal Server Error: invalid parameter 'group': "
                      "ha groups have been migrated to rules")

RULES = [
    {'rule': 'prefer-pve1', 'type': 'node-affinity', 'resources': 'vm:100,vm:101',
     'nodes': 'pve1:2,pve2:1', 'strict': 0, 'disable': 0, 'comment': 'web', 'order': 1},
    {'rule': 'keep-apart', 'type': 'resource-affinity', 'resources': 'vm:200,vm:201',
     'affinity': 'negative', 'order': 2},
]


def _load(name):
    return importlib.import_module(PKG + name)


@pytest.fixture
def api(monkeypatch):
    api = MagicMock()
    from ansible_collections.stevefulme1.proxmox.plugins.module_utils.proxmox import ProxmoxModule
    monkeypatch.setattr(ProxmoxModule, 'get_api', lambda self: api)
    # proxmox_ha_resource builds its own client rather than using ProxmoxModule.
    monkeypatch.setattr(_load('proxmox_ha_resource'), 'ProxmoxAPI', lambda **kw: api, raising=False)
    monkeypatch.setattr(_load('proxmox_ha_resource'), 'HAS_PROXMOXER', True)
    return api


@pytest.fixture
def run(module_args, capsys):
    def _run(name, params, check_mode=False):
        args = dict(module_args, _ansible_check_mode=check_mode)
        args.update(params)
        set_module_args(args)
        with pytest.raises(SystemExit) as exc:
            _load(name).main()
        result = json.loads(capsys.readouterr().out)
        assert exc.value.code == (1 if result.get('failed') else 0)
        return result
    return _run


class TestHaRuleInfo:
    def test_lists_rules(self, api, run):
        api.cluster.ha.rules.get.return_value = [dict(r) for r in RULES]
        result = run('proxmox_ha_rule_info', {}, check_mode=True)
        assert not result['changed']
        assert result['rules'] == RULES
        api.cluster.ha.rules.get.assert_called_once_with()

    def test_type_filter(self, api, run):
        # The API filters server-side; the module also filters, so a full list still narrows.
        api.cluster.ha.rules.get.return_value = [dict(r) for r in RULES]
        result = run('proxmox_ha_rule_info', {'type': 'resource-affinity'})
        assert [r['rule'] for r in result['rules']] == ['keep-apart']
        assert result['rules'][0]['affinity'] == 'negative'
        api.cluster.ha.rules.get.assert_called_once_with(type='resource-affinity')

    def test_single_rule(self, api, run):
        api.cluster.ha.rules.return_value.get.return_value = dict(RULES[0])
        result = run('proxmox_ha_rule_info', {'rule': 'prefer-pve1'})
        assert result['rules'] == [RULES[0]]
        api.cluster.ha.rules.assert_called_once_with('prefer-pve1')
        api.cluster.ha.rules.get.assert_not_called()

    def test_single_rule_type_mismatch(self, api, run):
        api.cluster.ha.rules.return_value.get.return_value = dict(RULES[0])
        result = run('proxmox_ha_rule_info', {'rule': 'prefer-pve1', 'type': 'resource-affinity'})
        assert result['rules'] == []

    def test_single_rule_missing(self, api, run):
        api.cluster.ha.rules.return_value.get.side_effect = Exception(
            "500 Internal Server Error: no such ha rule 'nope'")
        result = run('proxmox_ha_rule_info', {'rule': 'nope'})
        assert result['rules'] == []

    def test_empty(self, api, run):
        # An unclustered node has no rules configured.
        api.cluster.ha.rules.get.return_value = []
        assert run('proxmox_ha_rule_info', {})['rules'] == []
        api.cluster.ha.rules.get.return_value = None
        assert run('proxmox_ha_rule_info', {})['rules'] == []

    def test_invalid_type(self, api, run):
        result = run('proxmox_ha_rule_info', {'type': 'location'})
        assert result['failed']

    def test_api_error(self, api, run):
        api.cluster.ha.rules.get.side_effect = Exception('403 Forbidden: Permission check failed')
        result = run('proxmox_ha_rule_info', {})
        assert result['failed']
        assert 'Failed to list HA rules' in result['msg']
        assert 'Permission check failed' in result['msg']


class TestHaGroupInfo:
    def test_pve8_lists_groups(self, api, run):
        groups = [{'group': 'g1', 'nodes': 'pve1:1', 'restricted': 0, 'nofailback': 0, 'type': 'group'}]
        api.cluster.ha.groups.get.return_value = groups
        result = run('proxmox_ha_group_info', {})
        assert result['groups'] == groups
        assert result['resources'] == groups
        assert result['groups_migrated'] is False
        assert not result.get('warnings')

    def test_pve9_migrated_returns_empty_with_warning(self, api, run):
        api.cluster.ha.groups.get.side_effect = Exception(GROUPS_INDEX_ERR)
        result = run('proxmox_ha_group_info', {})
        assert not result.get('failed')
        assert result['groups'] == []
        assert result['resources'] == []
        assert result['groups_migrated'] is True
        # Warnings are plain strings on older ansible-core and structured dicts on 2.19+.
        assert 'proxmox_ha_rule_info' in json.dumps(result['warnings'])

    def test_other_errors_still_fail(self, api, run):
        api.cluster.ha.groups.get.side_effect = Exception('401 Unauthorized')
        result = run('proxmox_ha_group_info', {})
        assert result['failed']
        assert '401 Unauthorized' in result['msg']


class TestHaGroupPve9:
    def test_migrated_fails_clearly(self, api, run):
        api.cluster.ha.groups.get.side_effect = Exception(GROUPS_INDEX_ERR)
        result = run('proxmox_ha_group', {'group': 'g1', 'nodes': [{'node': 'pve1'}]})
        assert result['failed']
        assert 'migrated to HA rules' in result['msg']
        assert result['api_error'] == GROUPS_INDEX_ERR
        api.cluster.ha.groups.post.assert_not_called()


class TestHaResourcePve9:
    def test_group_rejected_fails_clearly(self, api, run):
        # PVE 9 hides 'group' on read, so a requested group always looks like a change.
        api.cluster.ha.resources.return_value.get.return_value = {
            'sid': 'vm:100', 'state': 'started', 'max_restart': 1, 'max_relocate': 1}
        api.cluster.ha.resources.return_value.put.side_effect = Exception(RESOURCE_GROUP_ERR)
        result = run('proxmox_ha_resource', {'sid': 'vm:100', 'group': 'g1'})
        assert result['failed']
        assert "'group' option is not supported" in result['msg']
        assert 'update' in result['msg']

    def test_create_without_group_ok(self, api, run):
        api.cluster.ha.resources.return_value.get.side_effect = Exception('no such resource')
        result = run('proxmox_ha_resource', {'sid': 'vm:100'})
        assert result['changed']
        api.cluster.ha.resources.post.assert_called_once_with(
            sid='vm:100', state='started', max_restart=1, max_relocate=1)
