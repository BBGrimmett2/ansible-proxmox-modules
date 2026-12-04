# -*- coding: utf-8 -*-
# Copyright: (c) 2026, sfulmer
# GNU General Public License v3.0+ (see COPYING or https://www.gnu.org/licenses/gpl-3.0.txt)

from __future__ import absolute_import, division, print_function
__metaclass__ = type

"""Tests for proxmox_acl module."""

import json
from unittest.mock import MagicMock

import pytest

from ansible_collections.stevefulme1.proxmox.plugins.modules import proxmox_acl
from tests.unit.conftest import set_module_args

EXISTING = [
    {"path": "/vms/100", "roleid": "PVEAdmin", "ugid": "admin@pve", "type": "user", "propagate": 1},
]


@pytest.fixture
def api(monkeypatch):
    api = MagicMock()
    api.access.acl.get.return_value = []
    monkeypatch.setattr(proxmox_acl.ProxmoxModule, 'get_api', lambda self: api)
    return api


@pytest.fixture
def run_module(api, module_args, capsys):
    def run(params, check_mode=False):
        args = dict(module_args, path="/vms/100", roles=["PVEAdmin"],
                    _ansible_check_mode=check_mode)
        args.update(params)
        set_module_args(args)
        with pytest.raises(SystemExit) as exc:
            proxmox_acl.main()
        result = json.loads(capsys.readouterr().out)
        assert exc.value.code == (1 if result.get('failed') else 0)
        return result
    return run


class TestAclAdd:
    def test_add_user_acl(self, api, run_module):
        result = run_module({"users": ["admin@pve"]})
        assert result['changed']
        api.access.acl.put.assert_called_once_with(
            path="/vms/100", roles="PVEAdmin", users="admin@pve", propagate=1,
        )

    def test_add_group_acl(self, api, run_module):
        result = run_module({"path": "/", "roles": ["PVEAuditor"], "groups": ["developers"], "propagate": False})
        assert result['changed']
        api.access.acl.put.assert_called_once_with(
            path="/", roles="PVEAuditor", groups="developers", propagate=0,
        )

    def test_add_check_mode(self, api, run_module):
        result = run_module({"users": ["admin@pve"]}, check_mode=True)
        assert result['changed']
        api.access.acl.put.assert_not_called()


class TestAclRemove:
    def test_remove_acl(self, api, run_module):
        api.access.acl.get.return_value = EXISTING
        result = run_module({"users": ["admin@pve"], "state": "absent"})
        assert result['changed']
        api.access.acl.put.assert_called_once_with(
            path="/vms/100", roles="PVEAdmin", users="admin@pve", propagate=1, delete=1,
        )

    def test_remove_absent_acl(self, api, run_module):
        result = run_module({"users": ["admin@pve"], "state": "absent"})
        assert not result['changed']
        api.access.acl.put.assert_not_called()


class TestAclIdempotent:
    def test_acl_already_present(self, api, run_module):
        api.access.acl.get.return_value = EXISTING
        result = run_module({"users": ["admin@pve"]})
        assert not result['changed']
        api.access.acl.put.assert_not_called()


class TestAclErrors:
    def test_api_error_fails_cleanly(self, api, run_module):
        api.access.acl.get.side_effect = Exception("boom")
        result = run_module({"users": ["admin@pve"]})
        assert result['failed']
        assert 'boom' in result['msg']
