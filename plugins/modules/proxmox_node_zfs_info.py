#!/usr/bin/python
# -*- coding: utf-8 -*-

# Copyright: (c) 2026, sfulmer
# GNU General Public License v3.0+ (see COPYING or https://www.gnu.org/licenses/gpl-3.0.txt)

from __future__ import absolute_import, division, print_function
__metaclass__ = type

DOCUMENTATION = r'''
---
module: proxmox_node_zfs_info
short_description: Read ZFS pools of a Proxmox VE node
version_added: "0.3.0"
description:
  - Lists the ZFS pools of a node with C(GET /nodes/{node}/disks/zfs).
  - With O(name), also returns the pool's detail from C(GET /nodes/{node}/disks/zfs/{name}), that is its
    state, status, scan, errors and the vdev tree with read, write and checksum error counters, plus a flat
    vdev list, error totals, and the RAID level and devices derived from the tree.
  - This is an info module and does not make any changes.
author:
  - Steve Fulmer (@stevefulme1)
options:
  node:
    description: The node to read.
    type: str
    required: true
  name:
    description:
      - A pool to return the detail of.
      - If the node has no pool of that name, RV(pool) is empty and RV(exists) is C(false).
    type: str
extends_documentation_fragment:
  - stevefulme1.proxmox.proxmox
'''

EXAMPLES = r'''
- name: List the ZFS pools of core01
  stevefulme1.proxmox.proxmox_node_zfs_info:
    api_host: core01.example.com
    api_user: root@pam
    api_password: secret
    node: core01
  register: zfs

- name: Read the layout and error counters of tank
  stevefulme1.proxmox.proxmox_node_zfs_info:
    api_host: core01.example.com
    api_user: root@pam
    api_password: secret
    node: core01
    name: tank
  register: tank

- name: The pool is healthy
  ansible.builtin.assert:
    that:
      - tank.pool.state == 'ONLINE'
      - tank.pool.error_totals.read + tank.pool.error_totals.write + tank.pool.error_totals.cksum == 0
'''

RETURN = r'''
pools:
  description: The node's pools as the API lists them.
  returned: always
  type: list
  elements: dict
  sample:
    - {"name": "tank", "size": 1992864825344, "alloc": 1253376, "free": 1992863571968, "frag": 0,
       "dedup": 1.0, "health": "ONLINE"}
exists:
  description: Whether the pool named by O(name) exists.
  returned: when O(name) is given
  type: bool
pool:
  description:
    - The detail of the pool named by O(name), as the API returns it (C(name), C(state), C(status),
      C(action), C(scan), C(errors), C(children)), plus C(vdevs), C(error_totals), C(raidlevel) and
      C(devices) computed by the module.
    - C(vdevs) is the vdev tree as a flat list; each entry has C(name), C(parent), C(state), C(leaf),
      C(read), C(write), C(cksum) and, where ZFS gives one, C(msg).
    - C(error_totals) sums C(read), C(write) and C(cksum) over the leaf devices.
    - C(raidlevel) is C(single), C(mirror), C(raid10), C(raidz), C(raidz2), C(raidz3) or C(draid*),
      or several joined with C(+) for a mixed pool. C(devices) lists the leaf devices of the data vdevs.
    - Empty when the pool doesn't exist.
  returned: when O(name) is given
  type: dict
  sample:
    name: tank
    state: ONLINE
    errors: No known data errors
    scan: "scrub repaired 0B in 00:00:01 with 0 errors on Sun Dec  7 00:24:02 2026"
    raidlevel: mirror
    devices: ["nvme-Samsung_SSD_990_PRO_2TB_S7DNNJ0X123456", "nvme-Samsung_SSD_990_PRO_2TB_S7DNNJ0X654321"]
    error_totals: {"read": 0, "write": 0, "cksum": 0}
'''

from ansible_collections.stevefulme1.proxmox.plugins.module_utils import _zfs as zfs
from ansible_collections.stevefulme1.proxmox.plugins.module_utils.proxmox import ProxmoxModule


def main():
    proxmox_module = ProxmoxModule(
        argument_spec=dict(
            node=dict(type='str', required=True),
            name=dict(type='str'),
        ),
        supports_check_mode=True,
    )
    module = proxmox_module.module
    node = module.params['node']
    name = module.params['name']
    api = proxmox_module.get_api()

    try:
        pools = zfs.list_pools(api, node)
    except Exception as e:
        module.fail_json(msg="Failed to list ZFS pools on node '{0}': {1}".format(node, e))
    result = dict(changed=False, pools=pools)

    if name:
        result['exists'] = any(p.get('name') == name for p in pools)
        result['pool'] = {}
        if result['exists']:
            try:
                detail = zfs.pool_detail(api, node, name)
            except Exception as e:
                module.fail_json(msg="Failed to read ZFS pool '{0}' on node '{1}': {2}".format(name, node, e),
                                 pools=pools)
            pool = dict(detail)
            pool['vdevs'] = zfs.flatten_vdevs(detail)
            pool['error_totals'] = zfs.error_totals(pool['vdevs'])
            pool['raidlevel'], pool['devices'] = zfs.layout(detail)
            result['pool'] = pool

    module.exit_json(**result)


if __name__ == '__main__':
    main()
