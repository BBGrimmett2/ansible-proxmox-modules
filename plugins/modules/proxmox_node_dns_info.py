#!/usr/bin/python
# -*- coding: utf-8 -*-
# Copyright: (c) 2026, sfulmer
# GNU General Public License v3.0+ (see COPYING or https://www.gnu.org/licenses/gpl-3.0.txt)

from __future__ import absolute_import, division, print_function
__metaclass__ = type

DOCUMENTATION = r'''
---
module: proxmox_node_dns_info
short_description: Query DNS settings of a Proxmox VE node
version_added: "0.3.0"
description:
  - Retrieve the DNS search domain and resolvers of a Proxmox VE node
    via the C(/nodes/{node}/dns) API endpoint.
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
- name: Get DNS settings
  stevefulme1.proxmox.proxmox_node_dns_info:
    api_host: pve1.example.com
    api_user: root@pam
    api_password: secret
    node: pve1
  register: node_dns
'''

RETURN = r'''
dns:
  description: DNS settings of the node.
  returned: success
  type: dict
  sample:
    search: example.com
    dns1: 192.0.2.53
    dns2: 192.0.2.54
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
        result = proxmox.nodes(node).dns.get()
    except Exception as e:
        module.fail_json(msg="Failed to get DNS settings on node '{0}': {1}".format(node, e))

    module.exit_json(changed=False, dns=result or {})


if __name__ == '__main__':
    main()
