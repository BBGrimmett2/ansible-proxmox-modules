#!/usr/bin/python
# -*- coding: utf-8 -*-
# Copyright: (c) 2026, sfulmer
# GNU General Public License v3.0+ (see COPYING or https://www.gnu.org/licenses/gpl-3.0.txt)

from __future__ import absolute_import, division, print_function
__metaclass__ = type

DOCUMENTATION = r'''
---
module: proxmox_node_apt_versions_info
short_description: Query installed Proxmox VE package versions on a node
version_added: "0.3.0"
description:
  - Retrieve the versions of the important Proxmox VE packages installed on a node,
    via the C(/nodes/{node}/apt/versions) API endpoint.
  - This is an info module and does not make any changes.
options:
  node:
    description: Target Proxmox VE node name.
    type: str
    required: true
author:
  - Steve Fulmer (@stevefulme1)
extends_documentation_fragment:
  - stevefulme1.proxmox.proxmox
'''

EXAMPLES = r'''
- name: Get installed package versions
  stevefulme1.proxmox.proxmox_node_apt_versions_info:
    api_host: pve1.example.com
    api_user: root@pam
    api_password: secret
    node: pve1
  register: pkg_versions
'''

RETURN = r'''
packages:
  description: Installed package versions as returned by the Proxmox VE API.
  returned: success
  type: list
  elements: dict
  sample:
    - Package: pve-manager
      Version: "8.4.1"
      OldVersion: "8.4.1"
      CurrentState: Installed
'''

from ansible_collections.stevefulme1.proxmox.plugins.module_utils.proxmox import ProxmoxModule


def main():
    proxmox_module = ProxmoxModule(
        argument_spec=dict(
            node=dict(type='str', required=True),
        ),
        supports_check_mode=True,
    )
    module = proxmox_module.module
    proxmox = proxmox_module.get_api()

    node = module.params['node']

    try:
        result = proxmox.nodes(node).apt.versions.get()
    except Exception as e:
        module.fail_json(msg="Failed to get package versions on node '{0}': {1}".format(node, e))

    module.exit_json(changed=False, packages=result or [])


if __name__ == '__main__':
    main()
