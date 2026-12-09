# -*- coding: utf-8 -*-
# Copyright: (c) 2026, sfulmer
# GNU General Public License v3.0+ (see COPYING or https://www.gnu.org/licenses/gpl-3.0.txt)

from __future__ import absolute_import, division, print_function
__metaclass__ = type

"""Fixtures shared by the Stage 4 module tests (HA rules, disks, ZFS, storage, replication).

``pve`` is a MagicMock standing in for the proxmoxer client. ``run`` runs a
module's main() and returns its JSON result. ``clock`` makes task polling
instant. Task status and log responses use PVE 9 shapes.
"""

import importlib
import json
from unittest.mock import MagicMock

import pytest

from tests.unit.conftest import set_module_args

PKG = 'ansible_collections.stevefulme1.proxmox.plugins.'


def load(name):
    return importlib.import_module(PKG + name)


def task(upid, status='stopped', exitstatus='OK'):
    """A /nodes/{node}/tasks/{upid}/status response."""
    parts = upid.split(':')
    result = {'upid': upid, 'node': parts[1], 'type': parts[5], 'id': parts[6], 'user': 'root@pam',
              'pid': 4242, 'pstart': 1234567, 'starttime': 1765300000, 'status': status}
    if status == 'stopped':
        result['exitstatus'] = exitstatus
    return result


@pytest.fixture
def clock(monkeypatch):
    cl = load('module_utils._cluster')
    now = {'t': 1000.0}
    monkeypatch.setattr(cl, '_now', lambda: now['t'])

    def sleep(seconds):
        now['t'] += seconds
    monkeypatch.setattr(cl, '_sleep', sleep)
    return now


@pytest.fixture
def pve(monkeypatch, clock):
    api = MagicMock()
    pm = load('module_utils.proxmox').ProxmoxModule

    def reconnect(self):
        self._api = api
        return api

    def get_api(self):
        self._api = api
        return api

    monkeypatch.setattr(pm, 'get_api', get_api)
    monkeypatch.setattr(pm, 'reconnect', reconnect)
    api.task_status = api.nodes.return_value.tasks.return_value.status.get
    api.task_log = api.nodes.return_value.tasks.return_value.log.get
    api.task_log.return_value = [{'n': 1, 't': 'starting'}, {'n': 2, 't': 'TASK OK'}]
    return api


@pytest.fixture
def run(module_args, capsys, pve):
    def _run(name, params, check_mode=False):
        args = dict(module_args, _ansible_check_mode=check_mode)
        args.update(params)
        set_module_args(args)
        with pytest.raises(SystemExit) as exc:
            load('modules.' + name).main()
        result = json.loads(capsys.readouterr().out)
        assert exc.value.code == (1 if result.get('failed') else 0), result
        return result
    return _run
