# -*- coding: utf-8 -*-
# Copyright: (c) 2026, sfulmer
# GNU General Public License v3.0+ (see COPYING or https://www.gnu.org/licenses/gpl-3.0.txt)

from __future__ import absolute_import, division, print_function
__metaclass__ = type

"""Tests for the read-only info modules added for storage content, replication, APT, DNS and time."""

import importlib
import json
from unittest.mock import MagicMock

import pytest

from tests.unit.conftest import set_module_args

PKG = 'ansible_collections.stevefulme1.proxmox.plugins.modules.'


def _load(name):
    return importlib.import_module(PKG + name)


@pytest.fixture
def api(monkeypatch):
    api = MagicMock()
    from ansible_collections.stevefulme1.proxmox.plugins.module_utils.proxmox import ProxmoxModule
    monkeypatch.setattr(ProxmoxModule, 'get_api', lambda self: api)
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


class TestStorageContentInfo:
    def test_lists_backups(self, api, run):
        content = api.nodes.return_value.storage.return_value.content
        content.get.return_value = [{'volid': 'pbs:backup/vm/100/x', 'content': 'backup', 'vmid': 100}]
        result = run('proxmox_storage_content_info', {'node': 'pve1', 'storage': 'pbs', 'content': 'backup', 'vmid': 100})
        assert not result['changed']
        assert result['contents'][0]['volid'] == 'pbs:backup/vm/100/x'
        api.nodes.assert_called_with('pve1')
        api.nodes.return_value.storage.assert_called_with('pbs')
        content.get.assert_called_once_with(content='backup', vmid=100)

    def test_no_filters(self, api, run):
        content = api.nodes.return_value.storage.return_value.content
        content.get.return_value = None
        result = run('proxmox_storage_content_info', {'node': 'pve1', 'storage': 'local'}, check_mode=True)
        assert result['contents'] == []
        content.get.assert_called_once_with()

    def test_api_error(self, api, run):
        api.nodes.return_value.storage.return_value.content.get.side_effect = Exception('no such storage')
        result = run('proxmox_storage_content_info', {'node': 'pve1', 'storage': 'nope'})
        assert result['failed']
        assert 'no such storage' in result['msg']


class TestReplicationInfo:
    JOBS = [
        {'id': '100-0', 'guest': 100, 'target': 'pve2', 'source': 'pve1'},
        {'id': '200-0', 'guest': 200, 'target': 'pve1', 'source': 'pve3'},
    ]

    def test_lists_jobs(self, api, run):
        api.cluster.replication.get.return_value = [dict(j) for j in self.JOBS]
        result = run('proxmox_replication_info', {})
        assert not result['changed']
        assert [j['id'] for j in result['jobs']] == ['100-0', '200-0']
        assert 'status' not in result['jobs'][0]
        api.nodes.assert_not_called()

    def test_filter_by_id(self, api, run):
        api.cluster.replication.get.return_value = [dict(j) for j in self.JOBS]
        result = run('proxmox_replication_info', {'rep_id': '200-0'})
        assert [j['id'] for j in result['jobs']] == ['200-0']

    def test_node_status_attached(self, api, run):
        api.cluster.replication.get.return_value = [dict(j) for j in self.JOBS]
        api.nodes.return_value.replication.get.return_value = [{'id': '100-0', 'fail_count': 0, 'last_sync': 1}]
        result = run('proxmox_replication_info', {'node': 'pve1'})
        api.nodes.assert_called_with('pve1')
        by_id = dict((j['id'], j) for j in result['jobs'])
        assert by_id['100-0']['status']['last_sync'] == 1
        assert 'status' not in by_id['200-0']

    def test_api_error(self, api, run):
        api.cluster.replication.get.side_effect = Exception('denied')
        result = run('proxmox_replication_info', {})
        assert result['failed']
        assert 'denied' in result['msg']


NODE_MODULES = [
    # module name, attribute chain under nodes(node), result key, sample payload
    ('proxmox_node_apt_repository_info', ('apt', 'repositories'), 'repositories', {'files': [], 'standard-repos': []}),
    ('proxmox_node_apt_versions_info', ('apt', 'versions'), 'packages', [{'Package': 'pve-manager', 'Version': '8.4.1'}]),
    ('proxmox_node_dns_info', ('dns',), 'dns', {'search': 'example.com', 'dns1': '192.0.2.53'}),
    ('proxmox_node_time_info', ('time',), 'time', {'timezone': 'UTC', 'time': 1}),
]


def _endpoint(api, chain):
    target = api.nodes.return_value
    for attr in chain:
        target = getattr(target, attr)
    return target


@pytest.mark.parametrize('name,chain,key,payload', NODE_MODULES, ids=[m[0] for m in NODE_MODULES])
class TestNodeInfoModules:
    def test_returns_payload(self, api, run, name, chain, key, payload):
        _endpoint(api, chain).get.return_value = payload
        result = run(name, {'node': 'pve1'})
        assert not result['changed']
        assert result[key] == payload
        api.nodes.assert_called_with('pve1')

    def test_check_mode_still_reads(self, api, run, name, chain, key, payload):
        _endpoint(api, chain).get.return_value = payload
        result = run(name, {'node': 'pve1'}, check_mode=True)
        assert result[key] == payload

    def test_api_error(self, api, run, name, chain, key, payload):
        _endpoint(api, chain).get.side_effect = Exception('node offline')
        result = run(name, {'node': 'pve1'})
        assert result['failed']
        assert 'node offline' in result['msg']

    def test_node_required(self, api, run, name, chain, key, payload):
        result = run(name, {})
        assert result['failed']
        assert 'node' in result['msg']
