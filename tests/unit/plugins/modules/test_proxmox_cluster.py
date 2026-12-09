# -*- coding: utf-8 -*-
# Copyright: (c) 2026, sfulmer
# GNU General Public License v3.0+ (see COPYING or https://www.gnu.org/licenses/gpl-3.0.txt)

from __future__ import absolute_import, division, print_function
__metaclass__ = type

"""Tests for proxmox_cluster, proxmox_cluster_join and proxmox_cluster_config_info.

API responses follow the shapes PVE 9 returns for /cluster/status,
/cluster/config/nodes, /cluster/config/totem and task status/log.
"""

import importlib
import json
from unittest.mock import MagicMock

import pytest

from tests.unit.conftest import set_module_args

PKG = 'ansible_collections.stevefulme1.proxmox.plugins.'
FP = ':'.join(['AB'] * 32)
CREATE_UPID = 'UPID:pve1:00002A3C:0001F2B7:6755C0D4:clustercreate:starbase:root@pam:'
JOIN_UPID = 'UPID:pve2:00003B1F:00021C44:6755C2A0:clusterjoin::root@pam:'

# --- /cluster/status -------------------------------------------------------
# A standalone node: no 'cluster' entry, nodeid 0.
PVE1_STANDALONE = [
    {'type': 'node', 'id': 'node/pve1', 'name': 'pve1', 'ip': '10.10.10.11', 'level': '',
     'local': 1, 'nodeid': 0, 'online': 1},
]
PVE2_STANDALONE = [
    {'type': 'node', 'id': 'node/pve2', 'name': 'pve2', 'ip': '10.10.10.12', 'level': '',
     'local': 1, 'nodeid': 0, 'online': 1},
]
PVE1_CLUSTERED = [
    {'type': 'cluster', 'id': 'cluster', 'name': 'starbase', 'nodes': 1, 'quorate': 1, 'version': 1},
    {'type': 'node', 'id': 'node/pve1', 'name': 'pve1', 'ip': '10.10.10.11', 'level': '',
     'local': 1, 'nodeid': 1, 'online': 1},
]
# pve2's view after joining pve1's cluster.
PVE2_JOINED = [
    {'type': 'cluster', 'id': 'cluster', 'name': 'starbase', 'nodes': 2, 'quorate': 1, 'version': 2},
    {'type': 'node', 'id': 'node/pve1', 'name': 'pve1', 'ip': '10.10.10.11', 'level': '',
     'local': 0, 'nodeid': 1, 'online': 1},
    {'type': 'node', 'id': 'node/pve2', 'name': 'pve2', 'ip': '10.10.10.12', 'level': '',
     'local': 1, 'nodeid': 2, 'online': 1},
]
PVE2_OTHER_CLUSTER = [
    {'type': 'cluster', 'id': 'cluster', 'name': 'lab', 'nodes': 2, 'quorate': 1, 'version': 4},
    {'type': 'node', 'id': 'node/pve2', 'name': 'pve2', 'ip': '10.10.10.12', 'level': '',
     'local': 1, 'nodeid': 1, 'online': 1},
    {'type': 'node', 'id': 'node/lab1', 'name': 'lab1', 'ip': '10.99.0.1', 'level': '',
     'local': 0, 'nodeid': 2, 'online': 1},
]

# --- /cluster/config/nodes (values are strings, as corosync.conf is parsed) --
PVE1_CONFIG_NODES = [
    {'name': 'pve1', 'node': 'pve1', 'nodeid': '1', 'quorum_votes': '1', 'ring0_addr': '10.10.10.11'},
]
JOINED_CONFIG_NODES = PVE1_CONFIG_NODES + [
    {'name': 'pve2', 'node': 'pve2', 'nodeid': '2', 'quorum_votes': '1', 'ring0_addr': '10.10.10.12'},
]
LAB_CONFIG_NODES = [
    {'name': 'pve2', 'node': 'pve2', 'nodeid': '1', 'quorum_votes': '1', 'ring0_addr': '10.10.10.12'},
    {'name': 'lab1', 'node': 'lab1', 'nodeid': '2', 'quorum_votes': '1', 'ring0_addr': '10.99.0.1'},
]
TOTEM = {'cluster_name': 'starbase', 'config_version': '2', 'interface': {'0': {'linknumber': '0'}},
         'ip_version': 'ipv4-6', 'link_mode': 'passive', 'secauth': 'on', 'version': '2'}


def _task(upid, node, kind, status='stopped', exitstatus='OK'):
    task = {'upid': upid, 'node': node, 'type': kind, 'id': 'starbase' if kind == 'clustercreate' else '',
            'user': 'root@pam', 'pid': 10812, 'pstart': 127671, 'starttime': 1733673172, 'status': status}
    if status == 'stopped':
        task['exitstatus'] = exitstatus
    return task


CREATE_OK = _task(CREATE_UPID, 'pve1', 'clustercreate')
CREATE_RUNNING = _task(CREATE_UPID, 'pve1', 'clustercreate', status='running')
JOIN_OK = _task(JOIN_UPID, 'pve2', 'clusterjoin')
JOIN_RUNNING = _task(JOIN_UPID, 'pve2', 'clusterjoin', status='running')


def _load(name):
    return importlib.import_module(PKG + name)


@pytest.fixture
def clock(monkeypatch):
    """Fake clock: sleeping advances time instantly."""
    cl = _load('module_utils._cluster')
    now = {'t': 1000.0}
    monkeypatch.setattr(cl, '_now', lambda: now['t'])

    def sleep(seconds):
        now['t'] += seconds
    monkeypatch.setattr(cl, '_sleep', sleep)
    return now


@pytest.fixture
def api(monkeypatch, clock):
    api = MagicMock()
    pm = _load('module_utils.proxmox').ProxmoxModule
    reconnects = []

    def reconnect(self):
        if reconnects:
            outcome = reconnects.pop(0)
            if isinstance(outcome, Exception):
                self._api = None
                raise outcome
        self._api = api
        return api

    monkeypatch.setattr(pm, 'get_api', lambda self: api)
    monkeypatch.setattr(pm, 'reconnect', reconnect)
    api.reconnects = reconnects
    api.task_status = api.nodes.return_value.tasks.return_value.status.get
    api.task_log = api.nodes.return_value.tasks.return_value.log.get
    api.task_log.return_value = [{'n': 1, 't': 'TASK OK'}]
    return api


@pytest.fixture
def run(module_args, capsys):
    def _run(name, params, check_mode=False):
        args = dict(module_args, _ansible_check_mode=check_mode)
        args.update(params)
        set_module_args(args)
        with pytest.raises(SystemExit) as exc:
            _load('modules.' + name).main()
        result = json.loads(capsys.readouterr().out)
        assert exc.value.code == (1 if result.get('failed') else 0)
        return result
    return _run


CREATE_ARGS = {'cluster_name': 'starbase', 'links': ['10.10.10.11']}
JOIN_ARGS = {'hostname': 'pve1.example.com', 'password': 'peer-secret', 'fingerprint': FP,
             'links': {'link0': '10.10.10.12'}}


class TestHelpers:
    cl = staticmethod(lambda: _load('module_utils._cluster'))

    @pytest.mark.parametrize('name', ['starbase', 'a', 'pve-cluster-001', 'A1'])
    def test_valid_cluster_names(self, name):
        assert self.cl().validate_cluster_name(name) is None

    @pytest.mark.parametrize('name', ['', '-lead', 'trail-', 'under_score', 'has.dot', 'sixteen-chars-xx'])
    def test_invalid_cluster_names(self, name):
        assert 'not a valid' in self.cl().validate_cluster_name(name)

    def test_links_list_and_dict(self):
        cl = self.cl()
        assert cl.normalize_links(['10.0.0.1', None, '10.0.2.1']) == ({0: '10.0.0.1', 2: '10.0.2.1'}, None)
        assert cl.normalize_links({'0': '10.0.0.1', 'link1': 'address=10.0.1.1,priority=5', 2: 'x'})[0] == {
            0: '10.0.0.1', 1: 'address=10.0.1.1,priority=5', 2: 'x'}

    @pytest.mark.parametrize('links, error', [
        ({'1': '10.0.1.1'}, 'must include link0'),
        (['10.0.0.1'] * 9, 'out of range'),
        ({'eth0': '10.0.0.1'}, 'not a link number'),
        ({'0': ''}, 'non-empty'),
        ({'0': 'a', 'link0': 'b'}, 'more than once'),
        ('10.0.0.1', 'list of link addresses or a dict'),
    ])
    def test_links_errors(self, links, error):
        assert error in self.cl().normalize_links(links)[1]

    def test_link_address(self):
        cl = self.cl()
        assert cl.link_address('10.0.0.1') == '10.0.0.1'
        assert cl.link_address('10.0.0.1,priority=10') == '10.0.0.1'
        assert cl.link_address('priority=10,address=FE80::1') == 'fe80::1'


class TestCluster:
    def test_standalone_creates(self, api, run):
        api.cluster.status.get.side_effect = [PVE1_STANDALONE, PVE1_CLUSTERED]
        api.cluster.config.post.return_value = CREATE_UPID
        api.task_status.side_effect = [CREATE_RUNNING, CREATE_OK]
        api.cluster.config.nodes.get.return_value = PVE1_CONFIG_NODES
        result = run('proxmox_cluster', dict(CREATE_ARGS, links={0: '10.10.10.11', 1: '10.20.20.11,priority=10'},
                                             nodeid=1, votes=1))
        assert result['changed'] is True
        api.cluster.config.post.assert_called_once_with(
            clustername='starbase', link0='10.10.10.11', link1='10.20.20.11,priority=10', nodeid=1, votes=1)
        api.nodes.assert_called_with('pve1')
        api.nodes.return_value.tasks.assert_called_with(CREATE_UPID)
        assert result['upid'] == CREATE_UPID
        assert result['cluster_name'] == 'starbase'
        assert result['nodeid'] == 1
        assert result['links'] == {'link0': '10.10.10.11'}
        assert result['cluster_status'] == PVE1_CLUSTERED

    def test_rerun_same_name_no_change(self, api, run):
        api.cluster.status.get.return_value = PVE1_CLUSTERED
        api.cluster.config.nodes.get.return_value = PVE1_CONFIG_NODES
        result = run('proxmox_cluster', dict(CREATE_ARGS, nodeid=1))
        assert result['changed'] is False
        assert result['nodeid'] == 1
        assert result['links'] == {'link0': '10.10.10.11'}
        assert result['upid'] is None
        api.cluster.config.post.assert_not_called()

    def test_existing_link0_differs_fails(self, api, run):
        api.cluster.status.get.return_value = PVE1_CLUSTERED
        api.cluster.config.nodes.get.return_value = PVE1_CONFIG_NODES
        result = run('proxmox_cluster', dict(CREATE_ARGS, links=['10.99.0.11'], nodeid=3))
        assert result['failed']
        assert "link0 is '10.10.10.11', not '10.99.0.11'" in result['msg']
        assert 'nodeid is 1, not 3' in result['msg']
        api.cluster.config.post.assert_not_called()

    def test_different_name_fails(self, api, run):
        api.cluster.status.get.return_value = PVE1_CLUSTERED
        result = run('proxmox_cluster', dict(CREATE_ARGS, cluster_name='other'))
        assert result['failed']
        assert "already in cluster 'starbase', not 'other'" in result['msg']
        api.cluster.config.post.assert_not_called()

    def test_check_mode_does_not_post(self, api, run):
        api.cluster.status.get.return_value = PVE1_STANDALONE
        result = run('proxmox_cluster', CREATE_ARGS, check_mode=True)
        assert result['changed'] is True
        assert result['links'] == {'link0': '10.10.10.11'}
        api.cluster.config.post.assert_not_called()

    def test_failed_task_fails(self, api, run):
        api.cluster.status.get.return_value = PVE1_STANDALONE
        api.cluster.config.post.return_value = CREATE_UPID
        api.task_status.return_value = _task(CREATE_UPID, 'pve1', 'clustercreate',
                                             exitstatus="command 'corosync-keygen -l -k /etc/corosync/authkey' "
                                                        "failed: exit code 1")
        api.task_log.return_value = [{'n': 1, 't': 'Generating corosync authkey'},
                                     {'n': 2, 't': 'authkey already exists'},
                                     {'n': 3, 't': "TASK ERROR: command 'corosync-keygen' failed: exit code 1"}]
        result = run('proxmox_cluster', CREATE_ARGS)
        assert result['failed']
        assert 'Cluster creation task {0} failed: command'.format(CREATE_UPID) in result['msg']
        assert result['log'][-1].startswith('TASK ERROR')
        assert result['upid'] == CREATE_UPID

    def test_timed_out_task_fails(self, api, run, clock):
        api.cluster.status.get.return_value = PVE1_STANDALONE
        api.cluster.config.post.return_value = CREATE_UPID
        api.task_status.return_value = CREATE_RUNNING
        result = run('proxmox_cluster', dict(CREATE_ARGS, timeout=30))
        assert result['failed']
        assert 'Timed out after 30s' in result['msg']
        assert result['log'] == ['TASK OK']
        assert 1030.0 <= clock['t'] <= 1030.0 + 3

    def test_restart_outage_tolerated(self, api, run):
        # corosync and pve-cluster restart during creation: status reads fail for a while.
        api.cluster.status.get.side_effect = [PVE1_STANDALONE, Exception('595 Connection refused'), PVE1_CLUSTERED]
        api.cluster.config.post.return_value = CREATE_UPID
        api.task_status.side_effect = [Exception('500 Internal Server Error: ipcc_send_rec failed'), CREATE_OK]
        api.cluster.config.nodes.get.return_value = PVE1_CONFIG_NODES
        result = run('proxmox_cluster', CREATE_ARGS)
        assert result['changed'] is True

    @pytest.mark.parametrize('params, error', [
        ({'cluster_name': 'bad_name'}, 'not a valid Proxmox VE cluster name'),
        ({'links': {'1': '10.0.1.1'}}, 'must include link0'),
        ({'nodeid': 0}, 'nodeid must be 1 or more'),
    ])
    def test_validation(self, api, run, params, error):
        result = run('proxmox_cluster', dict(CREATE_ARGS, **params))
        assert result['failed']
        assert error in result['msg']
        api.cluster.status.get.assert_not_called()


class TestClusterJoin:
    def test_joins_via_config_join(self, api, run):
        api.cluster.status.get.side_effect = [PVE2_STANDALONE, PVE2_JOINED]
        api.cluster.config.join.post.return_value = JOIN_UPID
        api.task_status.return_value = JOIN_OK
        api.cluster.config.nodes.get.return_value = JOINED_CONFIG_NODES
        result = run('proxmox_cluster_join', dict(JOIN_ARGS, nodeid=2, votes=1, cluster_name='starbase'))
        assert result['changed'] is True
        api.cluster.config.join.post.assert_called_once_with(
            hostname='pve1.example.com', password='peer-secret', fingerprint=FP, link0='10.10.10.12',
            nodeid=2, votes=1)
        api.cluster.join.post.assert_not_called()
        api.nodes.assert_called_with('pve2')
        assert result['cluster_name'] == 'starbase'
        assert result['nodeid'] == 2
        assert result['quorate'] is True
        assert result['links'] == {'link0': '10.10.10.12'}
        assert result['upid'] == JOIN_UPID
        assert result['cluster_status_before'] == PVE2_STANDALONE
        assert result['cluster_status'] == PVE2_JOINED

    def test_rerun_on_member_no_change(self, api, run):
        api.cluster.status.get.return_value = PVE2_JOINED
        api.cluster.config.nodes.get.return_value = JOINED_CONFIG_NODES
        result = run('proxmox_cluster_join', JOIN_ARGS)
        assert result['changed'] is False
        assert result['cluster_name'] == 'starbase'
        assert result['nodeid'] == 2
        assert result['quorate'] is True
        api.cluster.config.join.post.assert_not_called()

    def test_rerun_with_force_still_no_change(self, api, run):
        api.cluster.status.get.return_value = PVE2_JOINED
        api.cluster.config.nodes.get.return_value = JOINED_CONFIG_NODES
        result = run('proxmox_cluster_join', dict(JOIN_ARGS, hostname='10.10.10.11', force=True))
        assert result['changed'] is False
        api.cluster.config.join.post.assert_not_called()

    def test_member_link0_differs_fails(self, api, run):
        api.cluster.status.get.return_value = PVE2_JOINED
        api.cluster.config.nodes.get.return_value = JOINED_CONFIG_NODES
        result = run('proxmox_cluster_join', dict(JOIN_ARGS, links=['10.99.0.12']))
        assert result['failed']
        assert "link0 is '10.10.10.12', not '10.99.0.12'" in result['msg']
        api.cluster.config.join.post.assert_not_called()

    def test_other_cluster_fails(self, api, run):
        api.cluster.status.get.return_value = PVE2_OTHER_CLUSTER
        api.cluster.config.nodes.get.return_value = LAB_CONFIG_NODES
        result = run('proxmox_cluster_join', JOIN_ARGS)
        assert result['failed']
        assert "already in cluster 'lab', which does not include pve1.example.com" in result['msg']
        api.cluster.config.join.post.assert_not_called()

    def test_member_of_wrongly_named_cluster_fails(self, api, run):
        api.cluster.status.get.return_value = PVE2_JOINED
        api.cluster.config.nodes.get.return_value = JOINED_CONFIG_NODES
        result = run('proxmox_cluster_join', dict(JOIN_ARGS, cluster_name='other'))
        assert result['failed']
        assert "is not named 'other'" in result['msg']

    def test_other_cluster_with_force_joins(self, api, run):
        api.cluster.status.get.side_effect = [PVE2_OTHER_CLUSTER, PVE2_JOINED]
        api.cluster.config.nodes.get.side_effect = [LAB_CONFIG_NODES, JOINED_CONFIG_NODES]
        api.cluster.config.join.post.return_value = JOIN_UPID
        api.task_status.return_value = JOIN_OK
        result = run('proxmox_cluster_join', dict(JOIN_ARGS, force=True))
        assert result['changed'] is True
        assert api.cluster.config.join.post.call_args.kwargs['force'] == 1
        assert 'force=true' in json.dumps(result['warnings'])

    def test_connection_drops_tolerated(self, api, run):
        api.cluster.status.get.side_effect = [
            PVE2_STANDALONE,
            Exception('595 Errors during connection establishment, proxy handshake: Connection refused'),
            # The old ticket is signed with the node's previous authkey.
            Exception('401 Unauthorized: authentication failure'),
            PVE2_JOINED,
        ]
        api.task_status.side_effect = [Exception('595 Connection refused'), Exception('401 Unauthorized'), JOIN_OK]
        api.reconnects.extend([Exception('Connection refused'), None, None])
        api.cluster.config.join.post.return_value = JOIN_UPID
        api.cluster.config.nodes.get.return_value = JOINED_CONFIG_NODES
        result = run('proxmox_cluster_join', JOIN_ARGS)
        assert result['changed'] is True
        assert result['cluster_name'] == 'starbase'
        assert not api.reconnects

    def test_waits_for_running_task(self, api, run):
        api.cluster.status.get.side_effect = [PVE2_STANDALONE, PVE2_STANDALONE, PVE2_JOINED]
        api.task_status.side_effect = [JOIN_RUNNING, JOIN_OK]
        api.cluster.config.join.post.return_value = JOIN_UPID
        api.cluster.config.nodes.get.return_value = JOINED_CONFIG_NODES
        assert run('proxmox_cluster_join', JOIN_ARGS)['changed'] is True

    def test_not_converging_fails(self, api, run, clock):
        api.cluster.status.get.side_effect = [PVE2_STANDALONE] + [PVE2_OTHER_CLUSTER] * 100
        api.task_status.return_value = JOIN_OK
        api.cluster.config.join.post.return_value = JOIN_UPID
        api.cluster.config.nodes.get.return_value = LAB_CONFIG_NODES
        result = run('proxmox_cluster_join', dict(JOIN_ARGS, timeout=60))
        assert result['failed']
        assert "did not come back as a member of the cluster of pve1.example.com within 60s" in result['msg']
        assert result['cluster_status'] == PVE2_OTHER_CLUSTER
        assert result['upid'] == JOIN_UPID

    def test_failed_task_fails(self, api, run):
        api.cluster.status.get.return_value = PVE2_STANDALONE
        api.cluster.config.join.post.return_value = JOIN_UPID
        api.task_status.return_value = _task(JOIN_UPID, 'pve2', 'clusterjoin',
                                             exitstatus='detected the following error(s):\n'
                                                        '* this host already contains virtual guests')
        api.task_log.return_value = [{'n': 1, 't': 'detected the following error(s):'},
                                     {'n': 2, 't': '* this host already contains virtual guests'},
                                     {'n': 3, 't': 'TASK ERROR: Check if node may join a cluster failed!'}]
        result = run('proxmox_cluster_join', JOIN_ARGS)
        assert result['failed']
        assert 'Join task {0} failed'.format(JOIN_UPID) in result['msg']
        assert 'virtual guests' in result['log'][1]

    def test_check_mode_does_not_post(self, api, run):
        api.cluster.status.get.return_value = PVE2_STANDALONE
        result = run('proxmox_cluster_join', JOIN_ARGS, check_mode=True)
        assert result['changed'] is True
        assert result['links'] == {'link0': '10.10.10.12'}
        api.cluster.config.join.post.assert_not_called()

    def test_check_mode_on_member(self, api, run):
        api.cluster.status.get.return_value = PVE2_JOINED
        api.cluster.config.nodes.get.return_value = JOINED_CONFIG_NODES
        assert run('proxmox_cluster_join', JOIN_ARGS, check_mode=True)['changed'] is False

    @pytest.mark.parametrize('params, error', [
        ({'fingerprint': 'AB:CD'}, 'SHA-256'),
        ({'links': ['', '10.0.1.1']}, 'link0 must be a non-empty'),
        ({'cluster_name': 'x' * 16}, 'not a valid'),
    ])
    def test_validation(self, api, run, params, error):
        result = run('proxmox_cluster_join', dict(JOIN_ARGS, **params))
        assert result['failed']
        assert error in result['msg']
        api.cluster.status.get.assert_not_called()

    def test_fingerprint_and_links_required(self, api, run):
        args = dict(JOIN_ARGS)
        del args['fingerprint']
        del args['links']
        result = run('proxmox_cluster_join', args)
        assert result['failed']
        assert 'fingerprint' in result['msg'] and 'links' in result['msg']


class TestClusterConfigInfo:
    def test_clustered(self, api, run):
        api.cluster.status.get.return_value = PVE2_JOINED
        api.cluster.config.nodes.get.return_value = list(reversed(JOINED_CONFIG_NODES))
        api.cluster.config.totem.get.return_value = TOTEM
        result = run('proxmox_cluster_config_info', {}, check_mode=True)
        assert result['changed'] is False
        assert result['clustered'] is True
        assert result['cluster_name'] == 'starbase'
        assert result['nodes'] == JOINED_CONFIG_NODES
        assert result['totem'] == TOTEM

    def test_standalone_empty(self, api, run):
        api.cluster.status.get.return_value = PVE1_STANDALONE
        result = run('proxmox_cluster_config_info', {})
        assert not result.get('failed')
        assert result['clustered'] is False
        assert result['nodes'] == []
        assert result['totem'] == {}
        api.cluster.config.nodes.get.assert_not_called()

    def test_api_error(self, api, run):
        api.cluster.status.get.return_value = PVE2_JOINED
        api.cluster.config.nodes.get.side_effect = Exception('403 Forbidden: Permission check failed (/, Sys.Audit)')
        result = run('proxmox_cluster_config_info', {})
        assert result['failed']
        assert 'Permission check failed' in result['msg']
