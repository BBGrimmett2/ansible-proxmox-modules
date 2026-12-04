#!/usr/bin/python
# -*- coding: utf-8 -*-
# Copyright: (c) 2026, sfulmer
# GNU General Public License v3.0+ (see COPYING or https://www.gnu.org/licenses/gpl-3.0.txt)

from __future__ import absolute_import, division, print_function
__metaclass__ = type

DOCUMENTATION = r'''
---
module: proxmox_storage_content_info
short_description: List the contents of a Proxmox VE storage
version_added: "0.3.0"
description:
  - List volumes stored on a Proxmox VE storage via the
    C(/nodes/{node}/storage/{storage}/content) API endpoint.
  - Typical use is listing backup archives as evidence that guests can be
    restored, or listing ISO images and container templates.
  - This is an info module and does not make any changes.
options:
  node:
    description: Node through which the storage is queried.
    type: str
    required: true
  storage:
    description: Storage identifier, for example C(local) or C(pbs-backup).
    type: str
    required: true
  content:
    description:
      - Only list volumes of this content type.
      - When omitted, volumes of every content type are returned.
    type: str
    choices: ['backup', 'images', 'import', 'iso', 'rootdir', 'snippets', 'vztmpl']
  vmid:
    description: Only list volumes that belong to this guest ID.
    type: int
author:
  - Steve Fulmer (@stevefulme1)
extends_documentation_fragment:
  - stevefulme1.proxmox.proxmox
'''

EXAMPLES = r'''
- name: List backup archives on a PBS storage
  stevefulme1.proxmox.proxmox_storage_content_info:
    api_host: pve1.example.com
    api_user: root@pam
    api_password: secret
    node: pve1
    storage: pbs-backup
    content: backup
  register: backups

- name: List backups of a single guest
  stevefulme1.proxmox.proxmox_storage_content_info:
    api_host: pve1.example.com
    api_user: root@pam
    api_password: secret
    node: pve1
    storage: local
    content: backup
    vmid: 100
  register: vm100_backups
'''

RETURN = r'''
contents:
  description:
    - Volumes on the storage, as returned by the Proxmox VE API.
    - Fields depend on the content type and storage plugin; the common ones are shown in the sample.
  returned: success
  type: list
  elements: dict
  sample:
    - volid: "pbs-backup:backup/vm/100/2026-12-01T02:00:00Z"
      content: backup
      format: pbs-vm
      size: 4294967296
      ctime: 1764554400
      vmid: 100
      notes: "nightly"
      protected: 0
      verification:
        state: ok
        upid: "UPID:pbs:..."
'''

from ansible_collections.stevefulme1.proxmox.plugins.module_utils.proxmox import ProxmoxModule


def main():
    proxmox_module = ProxmoxModule(
        argument_spec=dict(
            node=dict(type='str', required=True),
            storage=dict(type='str', required=True),
            content=dict(type='str', choices=['backup', 'images', 'import', 'iso', 'rootdir', 'snippets', 'vztmpl']),
            vmid=dict(type='int'),
        ),
        supports_check_mode=True,
    )
    module = proxmox_module.module
    proxmox = proxmox_module.get_api()

    node = module.params['node']
    storage = module.params['storage']

    query = {}
    if module.params['content']:
        query['content'] = module.params['content']
    if module.params['vmid'] is not None:
        query['vmid'] = module.params['vmid']

    try:
        contents = proxmox.nodes(node).storage(storage).content.get(**query)
    except Exception as e:
        module.fail_json(msg="Failed to list content of storage '{0}' on node '{1}': {2}".format(storage, node, e))

    module.exit_json(changed=False, contents=contents or [])


if __name__ == '__main__':
    main()
