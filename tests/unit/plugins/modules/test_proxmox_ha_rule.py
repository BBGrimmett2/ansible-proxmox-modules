# -*- coding: utf-8 -*-
# Copyright: (c) 2026, sfulmer
# GNU General Public License v3.0+ (see COPYING or https://www.gnu.org/licenses/gpl-3.0.txt)

from __future__ import absolute_import, division, print_function
__metaclass__ = type

"""Tests for proxmox_ha_rule (H-016).

GET /cluster/ha/rules/{rule} on PVE 9 returns resources and nodes as sorted,
comma-separated strings, booleans as integers and the config digest.
"""

from tests.unit.plugins.modules.stage4_fixtures import clock, pve, run  # noqa: F401  pylint: disable=unused-import

DIGEST = '6b2e1c0d9a4f3e2b1a0c9d8e7f6a5b4c3d2e1f00'
NODE_RULE = {'rule': 'prefer-core01', 'type': 'node-affinity', 'resources': 'vm:100,vm:101',
             'nodes': 'core01:2,core02:1', 'strict': 0, 'order': 1, 'digest': DIGEST,
             'comment': 'web VMs'}
RES_RULE = {'rule': 'db-apart', 'type': 'resource-affinity', 'resources': 'vm:200,vm:201',
            'affinity': 'negative', 'order': 2, 'digest': DIGEST}


def _rules(pve):
    return pve.cluster.ha.rules


def _missing(pve, rule_id='prefer-core01'):
    _rules(pve).return_value.get.side_effect = Exception("no such ha rule '{0}'".format(rule_id))


def _existing(pve, rule):
    _rules(pve).return_value.get.side_effect = None
    _rules(pve).return_value.get.return_value = dict(rule)


CREATE = dict(rule='prefer-core01', type='node-affinity', resources=['vm:101', 'vm:100'],
              nodes={'core02': 1, 'core01': 2}, strict=False, comment='web VMs')


def test_create_node_affinity(pve, run):
    _missing(pve)
    result = run('proxmox_ha_rule', CREATE)
    assert result['changed']
    _rules(pve).post.assert_called_once_with(
        rule='prefer-core01', type='node-affinity', resources='vm:100,vm:101',
        nodes='core01:2,core02:1', strict=0, comment='web VMs')
    assert result['diff']['before'] == {}
    assert result['rule']['nodes'] == {'core01': 2, 'core02': 1}


def test_create_resource_affinity(pve, run):
    _missing(pve, 'db-apart')
    result = run('proxmox_ha_rule', dict(rule='db-apart', type='resource-affinity',
                                         resources=['vm:201', 'vm:200'], affinity='negative'))
    assert result['changed']
    _rules(pve).post.assert_called_once_with(rule='db-apart', type='resource-affinity',
                                             resources='vm:200,vm:201', affinity='negative')


def test_rerun_with_reordered_resources_and_nodes_is_no_change(pve, run):
    _existing(pve, NODE_RULE)
    params = dict(CREATE, resources=['vm:101', 'vm:100'], nodes=['core02:1', 'core01:2'])
    result = run('proxmox_ha_rule', params)
    assert not result['changed']
    _rules(pve).return_value.put.assert_not_called()
    _rules(pve).post.assert_not_called()
    assert result['diff']['before'] == result['diff']['after']


def test_node_without_priority_matches_priority_zero(pve, run):
    _existing(pve, dict(NODE_RULE, nodes='core01,core02:0'))
    result = run('proxmox_ha_rule', dict(rule='prefer-core01', nodes={'core02': 0, 'core01': 0}))
    assert not result['changed']


def test_priority_change_updates_with_digest(pve, run):
    _existing(pve, NODE_RULE)
    result = run('proxmox_ha_rule', dict(CREATE, nodes={'core01': 1, 'core02': 2}))
    assert result['changed']
    _rules(pve).return_value.put.assert_called_once_with(
        nodes='core01:1,core02:2', type='node-affinity', digest=DIGEST)
    assert result['diff']['before']['nodes'] == {'core01': 2, 'core02': 1}
    assert result['diff']['after']['nodes'] == {'core01': 1, 'core02': 2}


def test_unset_options_are_left_alone(pve, run):
    _existing(pve, dict(NODE_RULE, strict=1, disable=1))
    result = run('proxmox_ha_rule', dict(rule='prefer-core01', resources=['vm:100', 'vm:101']))
    assert not result['changed']


def test_empty_comment_uses_delete(pve, run):
    _existing(pve, NODE_RULE)
    result = run('proxmox_ha_rule', dict(rule='prefer-core01', comment=''))
    assert result['changed']
    _rules(pve).return_value.put.assert_called_once_with(type='node-affinity', delete='comment', digest=DIGEST)


def test_type_change_fails_without_writing(pve, run):
    _existing(pve, NODE_RULE)
    result = run('proxmox_ha_rule', dict(rule='prefer-core01', type='resource-affinity',
                                         resources=['vm:100', 'vm:101'], affinity='positive'))
    assert result['failed']
    assert "can't be changed" in result['msg']
    _rules(pve).return_value.put.assert_not_called()
    _rules(pve).return_value.delete.assert_not_called()
    _rules(pve).post.assert_not_called()


def test_check_mode_create_does_not_write(pve, run):
    _missing(pve)
    result = run('proxmox_ha_rule', CREATE, check_mode=True)
    assert result['changed']
    _rules(pve).post.assert_not_called()


def test_check_mode_update_does_not_write(pve, run):
    _existing(pve, NODE_RULE)
    result = run('proxmox_ha_rule', dict(rule='prefer-core01', strict=True), check_mode=True)
    assert result['changed']
    assert result['diff']['after']['strict'] is True
    _rules(pve).return_value.put.assert_not_called()


def test_absent_removes(pve, run):
    _existing(pve, RES_RULE)
    result = run('proxmox_ha_rule', dict(rule='db-apart', state='absent'))
    assert result['changed']
    _rules(pve).return_value.delete.assert_called_once_with()
    assert result['diff']['after'] == {}


def test_absent_missing_is_no_change(pve, run):
    _missing(pve, 'db-apart')
    result = run('proxmox_ha_rule', dict(rule='db-apart', state='absent'))
    assert not result['changed']
    _rules(pve).return_value.delete.assert_not_called()


def test_create_requires_type(pve, run):
    _missing(pve)
    result = run('proxmox_ha_rule', dict(rule='prefer-core01', resources=['vm:100']))
    assert result['failed']
    assert 'type is required' in result['msg']


def test_create_node_affinity_requires_nodes(pve, run):
    _missing(pve)
    result = run('proxmox_ha_rule', dict(rule='prefer-core01', type='node-affinity', resources=['vm:100']))
    assert result['failed']
    assert 'nodes' in result['msg']


def test_nodes_rejected_for_resource_affinity(pve, run):
    _existing(pve, RES_RULE)
    result = run('proxmox_ha_rule', dict(rule='db-apart', nodes=['core01']))
    assert result['failed']


def test_read_error_fails(pve, run):
    _rules(pve).return_value.get.side_effect = Exception('500 Internal Server Error')
    result = run('proxmox_ha_rule', CREATE)
    assert result['failed']
    _rules(pve).post.assert_not_called()


def test_invalid_priority_fails(pve, run):
    _missing(pve)
    result = run('proxmox_ha_rule', dict(CREATE, nodes=['core01:high']))
    assert result['failed']
    assert 'integer' in result['msg']


def test_node_affinity_default_affinity_is_no_change(pve, run):
    _existing(pve, NODE_RULE)
    result = run('proxmox_ha_rule', dict(rule='prefer-core01', affinity='positive'))
    assert not result['changed']
