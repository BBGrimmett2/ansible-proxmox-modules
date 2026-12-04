#!/usr/bin/python
# -*- coding: utf-8 -*-
# Copyright: (c) 2026, sfulmer
# GNU General Public License v3.0+ (see COPYING or https://www.gnu.org/licenses/gpl-3.0.txt)

from __future__ import absolute_import, division, print_function
__metaclass__ = type

DOCUMENTATION = r'''
---
module: proxmox_node_apt_repository_info
short_description: Query APT repository configuration on a Proxmox VE node
version_added: "0.3.0"
description:
  - Retrieve the APT repository configuration of a Proxmox VE node, including the state of the standard Proxmox repositories,
    via the C(/nodes/{node}/apt/repositories) API endpoint.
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
- name: Get APT repository configuration
  stevefulme1.proxmox.proxmox_node_apt_repository_info:
    api_host: pve1.example.com
    api_user: root@pam
    api_password: secret
    node: pve1
  register: apt_repos
'''

RETURN = r'''
repositories:
  description: APT repository configuration as returned by the Proxmox VE API (C(files), C(errors), C(infos), C(standard-repos), C(digest)).
  returned: success
  type: dict
  sample:
    digest: "3f2b..."
    errors: []
    files: []
    infos: []
    standard-repos:
      - handle: no-subscription
        name: No-Subscription
        status: 1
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
        result = proxmox.nodes(node).apt.repositories.get()
    except Exception as e:
        module.fail_json(msg="Failed to get APT repositories on node '{0}': {1}".format(node, e))

    module.exit_json(changed=False, repositories=result or {})


if __name__ == '__main__':
    main()
