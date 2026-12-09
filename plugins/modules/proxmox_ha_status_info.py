#!/usr/bin/python
# -*- coding: utf-8 -*-

# Copyright: (c) 2026, sfulmer
# GNU General Public License v3.0+ (see COPYING or https://www.gnu.org/licenses/gpl-3.0.txt)

from __future__ import absolute_import, division, print_function
__metaclass__ = type

DOCUMENTATION = r'''
---
module: proxmox_ha_status_info
short_description: Read the High Availability manager status of a Proxmox VE cluster
version_added: "0.3.0"
description:
  - Returns C(GET /cluster/ha/status/current) (quorum, the CRM master, each node's LRM and each
    resource's state and node) and C(GET /cluster/ha/status/manager_status) (the CRM's full state)
    as the API gives them, plus a per-resource summary.
  - When HA isn't configured, the module doesn't fail. Proxmox VE then reports only the C(quorum)
    and C(fencing) entries; RV(ha_configured) is C(false), RV(services) is empty and RV(master) is null.
    RV(manager_status) is empty unless it still lists resources.
  - This is an info module and does not make any changes.
author:
  - Steve Fulmer (@stevefulme1)
options: {}
extends_documentation_fragment:
  - stevefulme1.proxmox.proxmox
'''

EXAMPLES = r'''
- name: Read the HA status
  stevefulme1.proxmox.proxmox_ha_status_info:
    api_host: proxmox.example.com
    api_user: root@pam
    api_password: secret
  register: ha

- name: Every HA resource is started
  ansible.builtin.assert:
    that: ha.services | dict2items | rejectattr('value.state', 'eq', 'started') | list | length == 0
'''

RETURN = r'''
current:
  description: C(/cluster/ha/status/current) as the API returns it.
  returned: always
  type: list
  elements: dict
  sample:
    - {"id": "quorum", "type": "quorum", "node": "core01", "quorate": 1, "status": "OK"}
    - {"id": "master", "type": "master", "node": "core01", "status": "core01 (active, Tue Dec  9 10:00:00 2026)"}
    - {"id": "lrm:core01", "type": "lrm", "node": "core01", "status": "core01 (active, Tue Dec  9 10:00:01 2026)"}
    - {"id": "service:vm:100", "type": "service", "sid": "vm:100", "node": "core01", "state": "started",
       "request_state": "started", "crm_state": "started", "status": "vm:100 (core01, started)"}
manager_status:
  description:
    - C(/cluster/ha/status/manager_status) as the API returns it (C(manager_status), C(quorum), C(lrm_status)).
    - Empty when HA isn't configured.
  returned: always
  type: dict
ha_configured:
  description: Whether the cluster has HA resources or an active CRM master.
  returned: always
  type: bool
quorate:
  description: Whether the node answering the API is in a quorate partition.
  returned: always
  type: bool
master:
  description: The node running the active CRM master; null if there is none.
  returned: always
  type: str
  sample: core01
services:
  description: Entries of type C(service) by resource ID.
  returned: always
  type: dict
  sample: {"vm:100": {"node": "core01", "state": "started", "request_state": "started"}}
lrm:
  description: Entries of type C(lrm) by node name.
  returned: always
  type: dict
'''

from ansible_collections.stevefulme1.proxmox.plugins.module_utils import _cluster as cl
from ansible_collections.stevefulme1.proxmox.plugins.module_utils.proxmox import ProxmoxModule


def main():
    proxmox_module = ProxmoxModule(argument_spec=dict(), supports_check_mode=True)
    module = proxmox_module.module
    api = proxmox_module.get_api()

    try:
        current = api.cluster.ha.status.current.get() or []
    except Exception as e:
        module.fail_json(msg='Failed to read /cluster/ha/status/current: {0}'.format(e))
    try:
        manager_status = api.cluster.ha.status.manager_status.get() or {}
    except Exception as e:
        module.fail_json(msg='Failed to read /cluster/ha/status/manager_status: {0}'.format(e))

    services = dict((e['sid'], e) for e in current if e.get('type') == 'service' and e.get('sid'))
    lrm = dict((e['node'], e) for e in current if e.get('type') == 'lrm' and e.get('node'))
    master = next((e.get('node') for e in current if e.get('type') == 'master'), None)
    quorum = next((e for e in current if e.get('type') == 'quorum'), {})
    ha_configured = bool(services or master)
    if not ha_configured and not (manager_status.get('manager_status') or {}).get('service_status'):
        manager_status = {}

    module.exit_json(changed=False, current=current, manager_status=manager_status,
                     ha_configured=ha_configured, quorate=cl.pve_bool(quorum.get('quorate')),
                     master=master, services=services, lrm=lrm)


if __name__ == '__main__':
    main()
