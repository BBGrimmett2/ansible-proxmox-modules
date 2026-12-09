# -*- coding: utf-8 -*-
# Copyright: (c) 2026, sfulmer
# GNU General Public License v3.0+ (see COPYING or https://www.gnu.org/licenses/gpl-3.0.txt)

from __future__ import absolute_import, division, print_function
__metaclass__ = type

"""Tests for proxmox_ha_resource on PVE 9 (H-020).

GET /cluster/ha/resources/{sid} returns only the values that were set, plus
sid, type and digest; values at their defaults may be missing.
"""

from tests.unit.plugins.modules.stage4_fixtures import clock, pve, run  # noqa: F401  pylint: disable=unused-import

DIGEST = '1f2e3d4c5b6a79880f1e2d3c4b5a69788796a5b4'
MINIMAL = {'sid': 'vm:100', 'type': 'vm', 'state': 'started', 'digest': DIGEST}


def _res(pve):
    return pve.cluster.ha.resources


def _existing(pve, resource):
    _res(pve).return_value.get.side_effect = None
    _res(pve).return_value.get.return_value = dict(resource)


def _missing(pve):
    _res(pve).return_value.get.side_effect = Exception("no such resource 'vm:100'")


def _service(state, request_state='started', node='core01'):
    return {'id': 'service:vm:100', 'type': 'service', 'sid': 'vm:100', 'node': node, 'state': state,
            'request_state': request_state, 'crm_state': state, 'max_restart': 1, 'max_relocate': 1,
            'failback': 1, 'status': 'vm:100 ({0}, {1})'.format(node, state)}


QUORUM = {'id': 'quorum', 'type': 'quorum', 'node': 'core01', 'quorate': 1, 'status': 'OK'}
MASTER = {'id': 'master', 'type': 'master', 'node': 'core01', 'status': 'core01 (active, Tue Dec  9 10:00:00 2026)'}


def test_missing_defaults_converge(pve, run):
    _existing(pve, MINIMAL)
    result = run('proxmox_ha_resource', {'sid': 'vm:100'})
    assert not result['changed']
    _res(pve).return_value.put.assert_not_called()
    assert result['resource'] == {'sid': 'vm:100', 'state': 'started', 'max_restart': 1, 'max_relocate': 1,
                                  'failback': True, 'comment': ''}


def test_string_counts_converge(pve, run):
    _existing(pve, dict(MINIMAL, max_restart='3', max_relocate='2', failback='0'))
    result = run('proxmox_ha_resource', {'sid': 'vm:100', 'max_restart': 3, 'max_relocate': 2, 'failback': False})
    assert not result['changed']


def test_failback_change(pve, run):
    _existing(pve, MINIMAL)
    result = run('proxmox_ha_resource', {'sid': 'vm:100', 'failback': False})
    assert result['changed']
    _res(pve).return_value.put.assert_called_once_with(failback=0, digest=DIGEST)
    assert result['diff']['before']['failback'] is True
    assert result['diff']['after']['failback'] is False


def test_create_with_failback(pve, run):
    _missing(pve)
    result = run('proxmox_ha_resource', {'sid': 'vm:100', 'failback': False, 'comment': 'web'})
    assert result['changed']
    _res(pve).post.assert_called_once_with(sid='vm:100', state='started', max_restart=1, max_relocate=1,
                                           comment='web', failback=0)
    assert result['diff']['before'] == {}


def test_empty_comment_deletes(pve, run):
    _existing(pve, dict(MINIMAL, comment='old'))
    result = run('proxmox_ha_resource', {'sid': 'vm:100', 'comment': ''})
    assert result['changed']
    _res(pve).return_value.put.assert_called_once_with(delete='comment', digest=DIGEST)


def test_check_mode_does_not_write(pve, run):
    _existing(pve, MINIMAL)
    result = run('proxmox_ha_resource', {'sid': 'vm:100', 'ha_state': 'stopped', 'wait': True}, check_mode=True)
    assert result['changed']
    _res(pve).return_value.put.assert_not_called()
    pve.cluster.ha.status.current.get.assert_not_called()


def test_read_error_fails_instead_of_creating(pve, run):
    _res(pve).return_value.get.side_effect = Exception('596 Connection timed out')
    result = run('proxmox_ha_resource', {'sid': 'vm:100'})
    assert result['failed']
    _res(pve).post.assert_not_called()


def test_wait_until_started(pve, run):
    _missing(pve)
    pve.cluster.ha.status.current.get.side_effect = [
        [QUORUM, MASTER],
        [QUORUM, MASTER, _service('request_start')],
        [QUORUM, MASTER, _service('started')],
    ]
    result = run('proxmox_ha_resource', {'sid': 'vm:100', 'wait': True})
    assert result['changed']
    assert result['status']['state'] == 'started'
    assert pve.cluster.ha.status.current.get.call_count == 3


def test_wait_disabled_means_stopped(pve, run):
    _existing(pve, MINIMAL)
    pve.cluster.ha.status.current.get.return_value = [QUORUM, MASTER, _service('stopped', 'disabled')]
    result = run('proxmox_ha_resource', {'sid': 'vm:100', 'ha_state': 'disabled', 'wait': True})
    assert result['status']['state'] == 'stopped'


def test_wait_error_state_fails(pve, run):
    _existing(pve, MINIMAL)
    pve.cluster.ha.status.current.get.return_value = [QUORUM, MASTER, _service('error')]
    result = run('proxmox_ha_resource', {'sid': 'vm:100', 'wait': True})
    assert result['failed']
    assert 'error state' in result['msg']


def test_wait_timeout_fails(pve, run):
    _existing(pve, MINIMAL)
    pve.cluster.ha.status.current.get.return_value = [QUORUM, MASTER, _service('request_start')]
    result = run('proxmox_ha_resource', {'sid': 'vm:100', 'wait': True, 'timeout': 9})
    assert result['failed']
    assert 'Timed out' in result['msg']


def test_absent_waits_until_gone(pve, run):
    _existing(pve, MINIMAL)
    pve.cluster.ha.status.current.get.side_effect = [[QUORUM, _service('stopped')], [QUORUM]]
    result = run('proxmox_ha_resource', {'sid': 'vm:100', 'state': 'absent', 'wait': True})
    assert result['changed']
    _res(pve).return_value.delete.assert_called_once_with()
