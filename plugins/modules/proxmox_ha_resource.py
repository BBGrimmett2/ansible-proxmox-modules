# -*- coding: utf-8 -*-
# GNU General Public License v3.0+ (see COPYING or https://www.gnu.org/licenses/gpl-3.0.txt)

from __future__ import absolute_import, division, print_function
__metaclass__ = type

DOCUMENTATION = r'''
---
module: proxmox_ha_resource
short_description: Manage HA resources in Proxmox VE
version_added: "0.1.0"
description:
  - Create, update, or remove High Availability resources in a Proxmox VE cluster.
  - A resource is identified by its service ID (sid), e.g. C(vm:100) or C(ct:200).
  - Proxmox VE leaves out values that were never set. When comparing, the module treats a missing
    value as Proxmox VE's default (C(state=started), C(max_restart=1), C(max_relocate=1),
    C(failback=true)), so a resource at the defaults converges.
  - With O(wait), the module waits until the HA manager reports the requested state in
    C(/cluster/ha/status/current).
options:
  sid:
    description:
      - The service ID of the HA resource.
      - Format is C(type:id), for example C(vm:100) or C(ct:200).
    type: str
    required: true
  state:
    description: Whether the HA resource should be present or absent.
    type: str
    choices: ['present', 'absent']
    default: present
  ha_state:
    description: Requested HA state of the resource.
    type: str
    choices: ['started', 'stopped', 'ignored', 'disabled']
    default: started
  group:
    description:
      - The HA group for this resource.
      - Proxmox VE 8 and earlier only. Proxmox VE 9 replaced HA groups with HA rules and rejects
        this option once groups have been migrated; the module then fails with a message saying so.
        On Proxmox VE 9, leave it unset and place resources with node-affinity HA rules.
    type: str
  max_restart:
    description: Maximum number of restart attempts.
    type: int
    default: 1
  max_relocate:
    description: Maximum number of relocate attempts.
    type: int
    default: 1
  comment:
    description:
      - Description/comment for the HA resource.
      - An empty string removes the comment.
    type: str
  failback:
    description:
      - Proxmox VE 9. Whether the resource moves back to its highest-priority node (from node-affinity
        HA rules) when that node comes back online.
      - Not managed when unset. Proxmox VE's default is C(true).
    type: bool
  wait:
    description:
      - Wait until C(/cluster/ha/status/current) shows the resource in the requested state, or, with
        O(state=absent), no longer lists it.
      - C(started) waits for C(started), C(stopped) and C(disabled) wait for C(stopped), C(ignored) waits
        for C(ignored). The module fails at once if the resource enters the C(error) state.
    type: bool
    default: false
  timeout:
    description: Seconds to wait with O(wait).
    type: int
    default: 120
author:
  - "Proxmox Community (@proxmox-community)"
extends_documentation_fragment:
  - stevefulme1.proxmox.proxmox
'''

EXAMPLES = r'''
- name: Add VM 100 as HA resource
  proxmox_ha_resource:
    api_host: pve1.example.com
    api_user: root@pam
    api_password: secret
    sid: "vm:100"
    ha_state: started
    max_restart: 3
    max_relocate: 2
    state: present

- name: Remove HA resource for CT 200
  proxmox_ha_resource:
    api_host: pve1.example.com
    api_user: root@pam
    api_password: secret
    sid: "ct:200"
    state: absent
'''

RETURN = r'''
sid:
  description: The service ID of the HA resource.
  returned: success
  type: str
  sample: "vm:100"
ha_state:
  description: The requested HA state of the resource.
  returned: success
  type: str
  sample: "started"
resource:
  description: The resource after the run, with Proxmox VE defaults filled in; empty when removed.
  returned: success
  type: dict
  sample: {"sid": "vm:100", "state": "started", "max_restart": 1, "max_relocate": 1, "failback": true}
diff:
  description: The resource before and after, with defaults filled in.
  returned: success
  type: dict
status:
  description: The resource's entry in C(/cluster/ha/status/current) once the wait ended.
  returned: when O(wait=true) and O(state=present)
  type: dict
  sample: {"id": "service:vm:100", "type": "service", "sid": "vm:100", "node": "core01", "state": "started",
           "request_state": "started", "crm_state": "started", "status": "vm:100 (core01, started)"}
'''

from ansible_collections.stevefulme1.proxmox.plugins.module_utils import _cluster as cl
from ansible_collections.stevefulme1.proxmox.plugins.module_utils.proxmox import (
    ProxmoxModule,
    ha_groups_migrated,
)

# Proxmox VE defaults (pve-ha-manager PVE::HA::Resources); the API omits unset values.
DEFAULTS = dict(state='started', max_restart=1, max_relocate=1, failback=True, comment='')
WAIT_STATES = dict(started=('started',), stopped=('stopped',), disabled=('stopped',), ignored=('ignored',))


def get_ha_resource(module, proxmox, sid):
    """Return the HA resource dict for the given sid, or None if it doesn't exist."""
    try:
        return proxmox.cluster.ha.resources(sid).get()
    except Exception as e:
        if 'no such resource' in str(e):
            return None
        module.fail_json(msg="Failed to read HA resource '%s': %s" % (sid, str(e)))


def normalize(resource, sid):
    """An HA resource with missing values set to the Proxmox VE defaults."""
    if resource is None:
        return {}
    result = dict(sid=sid)
    for key, default in DEFAULTS.items():
        value = resource.get(key)
        if value is None:
            value = default
        elif key == 'failback':
            value = cl.pve_bool(value, default)
        elif key in ('max_restart', 'max_relocate'):
            value = cl.as_int(value)
        result[key] = value
    if resource.get('group'):
        result['group'] = resource['group']
    return result


def _fail_api(module, action, sid, exc):
    if ha_groups_migrated(exc):
        module.fail_json(
            msg="Failed to %s HA resource '%s': the 'group' option is not supported after HA groups "
                "were migrated to HA rules in Proxmox VE 9. Remove 'group' and use node-affinity "
                "HA rules instead." % (action, sid),
            api_error=str(exc))
    module.fail_json(msg="Failed to %s HA resource '%s': %s" % (action, sid, str(exc)))


def _service_entry(status, sid):
    for entry in status or []:
        if entry.get('type') == 'service' and entry.get('sid') == sid:
            return entry
    return None


def wait_for_state(proxmox_module, sid, ha_state, timeout, absent=False):
    module = proxmox_module.module
    wanted = WAIT_STATES[ha_state] if not absent else ()
    seen = {}

    def probe(api):
        entry = _service_entry(api.cluster.ha.status.current.get(), sid)
        seen['entry'] = entry
        if absent:
            return {} if entry is None else None
        if entry is None:
            return None
        if entry.get('state') in wanted or entry.get('state') == 'error':
            return entry
        return None

    entry, last_error = cl.poll(proxmox_module, cl._now() + timeout, probe)
    if entry is None:
        module.fail_json(
            msg="Timed out after {0}s waiting for HA resource '{1}' to {2}{3}".format(
                timeout, sid, 'disappear from the HA status' if absent else 'reach ' + '/'.join(wanted),
                ': {0}'.format(last_error) if last_error else '.'),
            sid=sid, status=seen.get('entry'))
    if not absent and entry.get('state') == 'error':
        module.fail_json(msg="HA resource '{0}' is in the error state: {1}".format(sid, entry.get('status')),
                         sid=sid, status=entry)
    return entry


def main():
    proxmox_module = ProxmoxModule(
        argument_spec=dict(
            sid=dict(type='str', required=True),
            state=dict(type='str', default='present', choices=['present', 'absent']),
            ha_state=dict(type='str', default='started', choices=['started', 'stopped', 'ignored', 'disabled']),
            group=dict(type='str'),
            max_restart=dict(type='int', default=1),
            max_relocate=dict(type='int', default=1),
            comment=dict(type='str'),
            failback=dict(type='bool'),
            wait=dict(type='bool', default=False),
            timeout=dict(type='int', default=120),
        ),
        supports_check_mode=True,
    )
    module = proxmox_module.module
    params = module.params
    sid = params['sid']
    proxmox = proxmox_module.get_api()

    existing = get_ha_resource(module, proxmox, sid)
    before = normalize(existing, sid)
    result = dict(sid=sid)

    if params['state'] == 'absent':
        changed = existing is not None
        if changed and not module.check_mode:
            try:
                proxmox.cluster.ha.resources(sid).delete()
            except Exception as e:
                module.fail_json(msg="Failed to delete HA resource '%s': %s" % (sid, str(e)))
            if params['wait']:
                wait_for_state(proxmox_module, sid, params['ha_state'], params['timeout'], absent=True)
        module.exit_json(changed=changed, resource={}, diff=dict(before=before, after={}), **result)

    desired = dict(state=params['ha_state'], max_restart=params['max_restart'], max_relocate=params['max_relocate'])
    for key in ('group', 'comment', 'failback'):
        if params[key] is not None:
            desired[key] = params[key]

    if existing is None:
        changed = True
        after = normalize(dict((k, v) for k, v in desired.items() if v != ''), sid)
        if not module.check_mode:
            create_params = dict(sid=sid)
            for key, value in desired.items():
                if key == 'comment' and not value:
                    continue
                create_params[key] = int(value) if isinstance(value, bool) else value
            try:
                proxmox.cluster.ha.resources.post(**create_params)
            except Exception as e:
                _fail_api(module, 'create', sid, e)
    else:
        update_params = {}
        delete = []
        after = dict(before)
        for key, value in desired.items():
            if before.get(key) == value:
                continue
            after[key] = value
            if key == 'comment' and value == '':
                delete.append('comment')
            else:
                update_params[key] = int(value) if isinstance(value, bool) else value
        changed = bool(update_params or delete)
        if changed and not module.check_mode:
            if delete:
                update_params['delete'] = ','.join(delete)
            if existing.get('digest'):
                update_params['digest'] = existing['digest']
            try:
                proxmox.cluster.ha.resources(sid).put(**update_params)
            except Exception as e:
                _fail_api(module, 'update', sid, e)

    if params['wait'] and not module.check_mode:
        result['status'] = wait_for_state(proxmox_module, sid, params['ha_state'], params['timeout'])
    result['ha_state'] = params['ha_state']
    module.exit_json(changed=changed, resource=after, diff=dict(before=before, after=after), **result)


if __name__ == '__main__':
    main()
