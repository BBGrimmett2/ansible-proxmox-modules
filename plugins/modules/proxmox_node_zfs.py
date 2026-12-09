#!/usr/bin/python
# -*- coding: utf-8 -*-
# Copyright: (c) 2026, sfulmer
# GNU General Public License v3.0+ (see COPYING or https://www.gnu.org/licenses/gpl-3.0.txt)

from __future__ import absolute_import, division, print_function
__metaclass__ = type

DOCUMENTATION = r'''
---
module: proxmox_node_zfs
short_description: Manage ZFS pools on Proxmox VE nodes
version_added: "1.0.0"
description:
  - Create or destroy ZFS pools on Proxmox VE nodes via the
    C(/nodes/{node}/disks/zfs) API endpoint.
  - When a pool with the requested name exists, the module compares its layout with O(raidlevel)
    and O(devices) and fails, without changing anything, when they differ. Devices match the pool's
    vdevs by device name, by-id link or a partition of either, as C(zpool status) shows them.
  - The module fails when the pool list can't be read, instead of trying to create the pool.
options:
  node:
    description: Target Proxmox VE node name.
    type: str
    required: true
  name:
    description: The ZFS pool name.
    type: str
    required: true
  devices:
    description:
      - List of block devices to use for the ZFS pool.
      - Required when creating a new pool (C(state=present)).
    type: list
    elements: str
  raidlevel:
    description:
      - The RAID level for the ZFS pool.
      - Required when creating a new pool (C(state=present)).
    type: str
    choices: ['single', 'mirror', 'raid10', 'raidz', 'raidz2', 'raidz3']
  ashift:
    description:
      - Pool sector size exponent (ashift value, e.g. 12 for 4K sectors).
    type: int
  compression:
    description:
      - Compression algorithm for the ZFS pool.
    type: str
    choices: ['on', 'off', 'gzip', 'lz4', 'lzjb', 'zle', 'zstd']
  add_storage:
    description:
      - Whether to automatically add the pool as a Proxmox storage.
    type: bool
    default: true
  wait:
    description:
      - Wait for the create or destroy task until O(timeout), and fail with the task's exit status
        and log tail if it doesn't end OK.
    type: bool
    default: false
  timeout:
    description: Seconds to wait with O(wait).
    type: int
    default: 600
  state:
    description:
      - Whether the ZFS pool should be present or absent.
    type: str
    choices: ['present', 'absent']
    default: present
author:
  - Steve Fulmer (@stevefulme1)
extends_documentation_fragment:
  - stevefulme1.proxmox.proxmox
'''

EXAMPLES = r'''
- name: Create a ZFS mirror pool
  stevefulme1.proxmox.proxmox_node_zfs:
    api_host: pve1.example.com
    api_user: root@pam
    api_password: secret
    node: pve1
    name: tank
    devices:
      - /dev/sdb
      - /dev/sdc
    raidlevel: mirror
    compression: lz4

- name: Create a single-disk ZFS pool
  stevefulme1.proxmox.proxmox_node_zfs:
    api_host: pve1.example.com
    api_user: root@pam
    api_password: secret
    node: pve1
    name: fast_pool
    devices:
      - /dev/nvme0n1
    raidlevel: single
    ashift: 12

- name: Destroy a ZFS pool
  stevefulme1.proxmox.proxmox_node_zfs:
    api_host: pve1.example.com
    api_user: root@pam
    api_password: secret
    node: pve1
    name: tank
    state: absent
'''

RETURN = r'''
name:
  description: The ZFS pool name.
  returned: success
  type: str
  sample: "tank"
upid:
  description: The task UPID returned by the API.
  returned: when created or destroyed, not check_mode
  type: str
task:
  description: The final status of the task.
  returned: when created or destroyed with O(wait=true)
  type: dict
raidlevel:
  description: The RAID level of the existing pool, as derived from its vdev tree.
  returned: when the pool existed
  type: str
  sample: mirror
devices:
  description: The leaf devices of the existing pool's data vdevs, as C(zpool status) names them.
  returned: when the pool existed
  type: list
  elements: str
'''

from ansible_collections.stevefulme1.proxmox.plugins.module_utils import _cluster as cl
from ansible_collections.stevefulme1.proxmox.plugins.module_utils import _zfs as zfs
from ansible_collections.stevefulme1.proxmox.plugins.module_utils.proxmox import ProxmoxModule


def main():
    argument_spec = dict(
        node=dict(type='str', required=True),
        name=dict(type='str', required=True),
        devices=dict(type='list', elements='str'),
        raidlevel=dict(type='str',
                       choices=['single', 'mirror', 'raid10', 'raidz', 'raidz2', 'raidz3']),
        ashift=dict(type='int'),
        compression=dict(type='str',
                         choices=['on', 'off', 'gzip', 'lz4', 'lzjb', 'zle', 'zstd']),
        add_storage=dict(type='bool', default=True),
        wait=dict(type='bool', default=False),
        timeout=dict(type='int', default=600),
        state=dict(type='str', default='present', choices=['present', 'absent']),
    )

    proxmox = ProxmoxModule(
        argument_spec=argument_spec,
        supports_check_mode=True,
        required_if=[
            ['state', 'present', ['devices', 'raidlevel']],
        ],
    )
    module = proxmox.module
    params = module.params
    node = params['node']
    name = params['name']
    state = params['state']

    api = proxmox.get_api()
    result = dict(name=name)
    try:
        pools = zfs.list_pools(api, node)
    except Exception as e:
        module.fail_json(msg="Failed to list ZFS pools on node '%s': %s" % (node, str(e)), **result)
    exists = any(p.get('name') == name for p in pools)

    def wait(upid, what):
        if params['wait']:
            extra = dict((k, v) for k, v in result.items() if k != 'upid')
            result['task'] = cl.wait_for_task(proxmox, upid, params['timeout'], what, **extra)

    if state == 'absent':
        if not exists:
            module.exit_json(changed=False, **result)
        changed = True
        if not module.check_mode:
            try:
                upid = api.nodes(node).disks.zfs(name).delete()
                result['upid'] = upid
            except Exception as e:
                module.fail_json(
                    msg="Failed to destroy ZFS pool '%s' on node '%s': %s"
                    % (name, node, str(e)))
            wait(upid, 'ZFS pool destroy')
        module.exit_json(changed=changed, **result)

    # state == present
    if exists:
        try:
            detail = zfs.pool_detail(api, node, name)
            disks = api.nodes(node).disks.list.get() or []
        except Exception as e:
            module.fail_json(msg="Failed to read ZFS pool '%s' on node '%s': %s" % (name, node, str(e)), **result)
        raidlevel, leaves = zfs.layout(detail)
        result.update(raidlevel=raidlevel, devices=leaves)
        problems = []
        if raidlevel != params['raidlevel']:
            problems.append("raidlevel is '{0}', not '{1}'".format(raidlevel, params['raidlevel']))
        missing, extra = zfs.match_devices(params['devices'], leaves, disks)
        if missing:
            problems.append('requested devices not in the pool: {0}'.format(', '.join(missing)))
        if extra:
            problems.append('pool devices not requested: {0}'.format(', '.join(extra)))
        if problems:
            module.fail_json(
                msg="ZFS pool '{0}' on node '{1}' exists with a different layout: {2}. Nothing was changed.".format(
                    name, node, '; '.join(problems)),
                **result)
        module.exit_json(changed=False, **result)

    changed = True
    if not module.check_mode:
        post_params = dict(
            name=name,
            raidlevel=params['raidlevel'],
            devices=' '.join(params['devices']),
            add_storage=1 if params['add_storage'] else 0,
        )
        if params.get('ashift') is not None:
            post_params['ashift'] = params['ashift']
        if params.get('compression'):
            post_params['compression'] = params['compression']
        try:
            upid = api.nodes(node).disks.zfs.post(**post_params)
            result['upid'] = upid
        except Exception as e:
            module.fail_json(
                msg="Failed to create ZFS pool '%s' on node '%s': %s"
                % (name, node, str(e)))
        wait(upid, 'ZFS pool create')

    module.exit_json(changed=changed, **result)


if __name__ == '__main__':
    main()
