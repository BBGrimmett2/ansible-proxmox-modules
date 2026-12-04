# -*- coding: utf-8 -*-
# Copyright: (c) 2026, sfulmer
# GNU General Public License v3.0+ (see COPYING or https://www.gnu.org/licenses/gpl-3.0.txt)

from __future__ import absolute_import, division, print_function
__metaclass__ = type

"""Keep meta/runtime.yml action_groups in sync with plugins/modules/.

Consumers rely on ``module_defaults: {group/stevefulme1.proxmox.proxmox: ...}``
to set API credentials once; a module missing from its group silently ignores
those defaults and fails with "missing required arguments".
"""

import pathlib

import yaml

ROOT = pathlib.Path(__file__).resolve().parents[3]
MODULES = sorted(p.stem for p in (ROOT / 'plugins' / 'modules').glob('*.py') if p.stem != '__init__')
GROUPS = yaml.safe_load((ROOT / 'meta' / 'runtime.yml').read_text())['action_groups']


def _expected_group(module_name):
    return 'pbs' if module_name.startswith('proxmox_pbs_') else 'proxmox'


def test_only_known_groups():
    assert set(GROUPS) == {'proxmox', 'pbs'}


def test_every_module_in_its_group():
    missing = [m for m in MODULES if m not in GROUPS[_expected_group(m)]]
    assert not missing, 'add to meta/runtime.yml action_groups: {0}'.format(missing)


def test_no_unknown_or_misplaced_entries():
    for group, members in GROUPS.items():
        wrong = [m for m in members if m not in MODULES or _expected_group(m) != group]
        assert not wrong, 'stale or misplaced entries in action_groups.{0}: {1}'.format(group, wrong)


def test_groups_sorted_without_duplicates():
    for group, members in GROUPS.items():
        assert members == sorted(set(members)), 'action_groups.{0} must be sorted and unique'.format(group)


def test_group_members_accept_common_auth_options():
    """Every grouped module must accept the options module_defaults will inject."""
    for module_name in MODULES:
        source = (ROOT / 'plugins' / 'modules' / (module_name + '.py')).read_text()
        uses_common_args = 'ProxmoxModule(' in source or 'PROXMOX_COMMON_ARGS' in source
        declares_args = all('{0}=dict('.format(opt) in source for opt in ('api_host', 'api_user', 'api_password'))
        assert uses_common_args or declares_args, '{0} does not accept api_host/api_user/api_password'.format(module_name)
