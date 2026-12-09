# -*- coding: utf-8 -*-
# Copyright: (c) 2026, sfulmer
# GNU General Public License v3.0+ (see COPYING or https://www.gnu.org/licenses/gpl-3.0.txt)

from __future__ import absolute_import, division, print_function
__metaclass__ = type

"""Tests for proxmox_ha_status_info (H-021), with PVE 9 status shapes."""

from tests.unit.plugins.modules.stage4_fixtures import clock, pve, run  # noqa: F401  pylint: disable=unused-import

QUORUM = {'id': 'quorum', 'type': 'quorum', 'node': 'core01', 'quorate': 1, 'status': 'OK'}
FENCING = {'id': 'fencing', 'type': 'fencing', 'node': 'core01', 'status': 'standby'}
CURRENT = [
    QUORUM,
    {'id': 'master', 'type': 'master', 'node': 'core01', 'status': 'core01 (active, Tue Dec  9 10:00:00 2026)',
     'timestamp': 1765296000},
    {'id': 'lrm:core01', 'type': 'lrm', 'node': 'core01', 'status': 'core01 (active, Tue Dec  9 10:00:01 2026)',
     'timestamp': 1765296001},
    {'id': 'lrm:core02', 'type': 'lrm', 'node': 'core02', 'status': 'core02 (idle, Tue Dec  9 10:00:02 2026)',
     'timestamp': 1765296002},
    {'id': 'fencing', 'type': 'fencing', 'node': 'core01', 'status': 'armed (CRM watchdog active)'},
    {'id': 'service:vm:100', 'type': 'service', 'sid': 'vm:100', 'node': 'core01', 'state': 'started',
     'request_state': 'started', 'crm_state': 'started', 'failback': 1, 'max_relocate': 1, 'max_restart': 1,
     'status': 'vm:100 (core01, started)'},
]
MANAGER = {
    'manager_status': {'master_node': 'core01', 'timestamp': 1765296000,
                       'node_status': {'core01': 'online', 'core02': 'online'},
                       'service_status': {'vm:100': {'node': 'core01', 'state': 'started', 'uid': 'kq0bVXyVL'}}},
    'quorum': {'node': 'core01', 'quorate': '1'},
    'lrm_status': {'core01': {'mode': 'active', 'state': 'active', 'timestamp': 1765296001, 'results': {}}},
}


def test_returns_status(pve, run):
    pve.cluster.ha.status.current.get.return_value = CURRENT
    pve.cluster.ha.status.manager_status.get.return_value = MANAGER
    result = run('proxmox_ha_status_info', {})
    assert not result['changed']
    assert result['current'] == CURRENT
    assert result['manager_status'] == MANAGER
    assert result['ha_configured'] is True
    assert result['quorate'] is True
    assert result['master'] == 'core01'
    assert result['services']['vm:100']['state'] == 'started'
    assert sorted(result['lrm']) == ['core01', 'core02']


def test_not_configured_is_empty(pve, run):
    pve.cluster.ha.status.current.get.return_value = [QUORUM, FENCING]
    pve.cluster.ha.status.manager_status.get.return_value = {'quorum': {'node': 'core01', 'quorate': '1'},
                                                             'lrm_status': {}, 'manager_status': {}}
    result = run('proxmox_ha_status_info', {})
    assert not result.get('failed')
    assert result['ha_configured'] is False
    assert result['services'] == {}
    assert result['master'] is None
    assert result['manager_status'] == {}


def test_null_responses_are_empty(pve, run):
    pve.cluster.ha.status.current.get.return_value = None
    pve.cluster.ha.status.manager_status.get.return_value = None
    result = run('proxmox_ha_status_info', {})
    assert result['current'] == []
    assert result['manager_status'] == {}


def test_api_error_fails(pve, run):
    pve.cluster.ha.status.current.get.side_effect = Exception('403 Forbidden: Permission check failed')
    result = run('proxmox_ha_status_info', {})
    assert result['failed']
