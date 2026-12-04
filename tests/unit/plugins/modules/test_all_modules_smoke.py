# -*- coding: utf-8 -*-
# Copyright: (c) 2026, sfulmer
# GNU General Public License v3.0+ (see COPYING or https://www.gnu.org/licenses/gpl-3.0.txt)

from __future__ import absolute_import, division, print_function
__metaclass__ = type

"""Smoke test: run main() of every module with minimal valid arguments.

Guards against modules that crash before doing any real work, for example by
treating the ``ProxmoxModule`` wrapper as an ``AnsibleModule``
(``'ProxmoxModule' object has no attribute 'params'``).  Every module must end
in ``exit_json`` or ``fail_json``; any other exception fails the test.

Arguments are generated from each module's real argument spec, captured by
intercepting ``AnsibleModule.__init__``, so the test needs no per-module
fixtures and automatically covers new modules.
"""

import importlib
import pathlib

import pytest
from unittest.mock import MagicMock

from ansible.module_utils import basic
from ansible_collections.stevefulme1.proxmox.plugins.module_utils import proxmox as proxmox_utils
from tests.unit.conftest import set_module_args

MODULES_DIR = pathlib.Path(__file__).resolve().parents[4] / 'plugins' / 'modules'
MODULE_NAMES = sorted(p.stem for p in MODULES_DIR.glob('*.py') if p.stem != '__init__')

# Messages AnsibleModule emits when argument validation fails.  Failing here
# means the module never reached its own code, so the smoke test proved
# nothing; treat it as a test bug (fix the generated args) rather than a pass.
ARG_VALIDATION_MARKERS = (
    'missing required arguments',
    'parameters are mutually exclusive',
    'one of the following is required',
    'parameters are required together',
    'but all of the following are missing',
    'but any of the following are missing',
    'value of ',
    'Unsupported parameters',
    'is of type',
    'cannot be converted',
)


class AnsibleExitJson(Exception):
    pass


class AnsibleFailJson(Exception):
    pass


class _SpecCaptured(Exception):
    pass


def _exit_json(self, **kwargs):
    raise AnsibleExitJson(kwargs)


def _fail_json(self, msg='', **kwargs):
    kwargs['msg'] = msg
    raise AnsibleFailJson(kwargs)


def _dummy_value(name, spec):
    if spec.get('choices'):
        return list(spec['choices'])[0]
    if spec.get('default') is not None:
        return spec['default']
    opt_type = spec.get('type', 'str')
    if opt_type == 'bool':
        return False
    if opt_type == 'int':
        return 100
    if opt_type == 'float':
        return 1.0
    if opt_type == 'list':
        elements = spec.get('elements', 'str')
        if elements == 'dict':
            sub = spec.get('options') or {}
            return [_required_suboptions(sub)]
        if elements == 'int':
            return [100]
        return ['test']
    if opt_type == 'dict':
        return _required_suboptions(spec.get('options') or {})
    if opt_type == 'path':
        return '/tmp/test'
    if name == 'node' or name.endswith('_node'):
        return 'pve1'
    return 'test'


def _required_suboptions(options):
    return dict(
        (k, _dummy_value(k, v)) for k, v in options.items() if v.get('required')
    )


def _capture_spec(monkeypatch, mod):
    captured = {}

    def fake_init(self, argument_spec, **kwargs):
        captured['argument_spec'] = argument_spec
        captured.update(kwargs)
        raise _SpecCaptured()

    monkeypatch.setattr(basic.AnsibleModule, '__init__', fake_init)
    set_module_args({})
    with pytest.raises(_SpecCaptured):
        mod.main()
    monkeypatch.undo()
    return captured


def _build_args(captured):
    spec = captured['argument_spec']
    args = dict(
        api_host='pve.example.invalid',
        api_user='root@pam',
        api_password='secret',
        validate_certs=False,
    )
    for name, opt in spec.items():
        if name in args or not opt.get('required'):
            continue
        args[name] = _dummy_value(name, opt)

    for group in captured.get('required_one_of') or []:
        if not any(args.get(k) is not None for k in group):
            args[group[0]] = _dummy_value(group[0], spec.get(group[0], {}))

    # Satisfy required_if for the values we already chose.  Loop until stable
    # because a newly-added option can trigger another rule.
    for _ in range(5):
        before = dict(args)
        for rule in captured.get('required_if') or []:
            key, value, requirements = rule[0], rule[1], rule[2]
            any_of = len(rule) > 3 and rule[3]
            current = args.get(key, spec.get(key, {}).get('default'))
            if current != value:
                continue
            missing = [r for r in requirements if args.get(r) is None]
            if any_of and len(missing) < len(requirements):
                continue
            for r in (missing[:1] if any_of else missing):
                args[r] = _dummy_value(r, spec.get(r, {}))
        if args == before:
            break

    for group in captured.get('required_together') or []:
        if any(args.get(k) is not None for k in group):
            for k in group:
                if args.get(k) is None:
                    args[k] = _dummy_value(k, spec.get(k, {}))

    # Drop later members of mutually-exclusive groups we may have populated.
    for group in captured.get('mutually_exclusive') or []:
        present = [k for k in group if args.get(k) is not None]
        for k in present[1:]:
            if k in ('api_host', 'api_user', 'api_password'):
                continue
            args.pop(k)
    return args


def _chainable_api():
    api = MagicMock(name='ProxmoxAPI()')
    return api


@pytest.mark.parametrize('check_mode', [False, True], ids=['run', 'check'])
@pytest.mark.parametrize('module_name', MODULE_NAMES)
def test_module_main_exits_cleanly(module_name, check_mode, monkeypatch):
    mod = importlib.import_module(
        'ansible_collections.stevefulme1.proxmox.plugins.modules.{0}'.format(module_name)
    )
    captured = _capture_spec(monkeypatch, mod)
    args = _build_args(captured)
    args['_ansible_check_mode'] = check_mode

    api = _chainable_api()
    factory = MagicMock(return_value=api)
    monkeypatch.setattr(proxmox_utils, 'ProxmoxAPI', factory, raising=False)
    monkeypatch.setattr(proxmox_utils, 'HAS_PROXMOXER', True, raising=False)
    if hasattr(mod, 'ProxmoxAPI'):
        monkeypatch.setattr(mod, 'ProxmoxAPI', factory)
    if hasattr(mod, 'HAS_PROXMOXER'):
        monkeypatch.setattr(mod, 'HAS_PROXMOXER', True)
    monkeypatch.setattr(basic.AnsibleModule, 'exit_json', _exit_json)
    monkeypatch.setattr(basic.AnsibleModule, 'fail_json', _fail_json)

    set_module_args(args)
    try:
        mod.main()
    except AnsibleExitJson:
        return
    except AnsibleFailJson as e:
        msg = str(e.args[0].get('msg', ''))
        assert not any(m in msg for m in ARG_VALIDATION_MARKERS), (
            'generated args failed validation, module code was never reached: '
            '{0} (args={1})'.format(msg, args)
        )
        return
    # Anything else (AttributeError, TypeError, NameError, ...) propagates
    # and fails the test with its traceback.
    pytest.fail('{0}.main() returned without calling exit_json or fail_json'.format(module_name))
