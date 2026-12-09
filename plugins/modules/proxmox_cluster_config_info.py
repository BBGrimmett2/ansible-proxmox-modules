#!/usr/bin/python
# -*- coding: utf-8 -*-
# Copyright: (c) 2026, sfulmer
# GNU General Public License v3.0+ (see COPYING or https://www.gnu.org/licenses/gpl-3.0.txt)
from __future__ import absolute_import, division, print_function
__metaclass__ = type

DOCUMENTATION = r'''
---
module: proxmox_cluster_config_info
short_description: Read the Corosync node list and totem settings of a Proxmox VE cluster
description:
  - Read the Corosync configuration with C(GET /cluster/config/nodes) and C(GET /cluster/config/totem).
  - On a standalone node, which has no Corosync configuration, returns an empty node list and
    totem without failing.
  - This is an info module and does not make any changes.
  - Expected votes, total votes and the quorum threshold are not in the PVE API; use C(pvecm status) for those.
version_added: "1.2.0"
author:
  - Steve Fulmer (@stevefulme1)
extends_documentation_fragment:
  - stevefulme1.proxmox.proxmox
'''

EXAMPLES = r'''
- name: Read the Corosync node list
  stevefulme1.proxmox.proxmox_cluster_config_info:
    api_host: pve1.example.com
    api_user: root@pam
    api_password: "{{ vault_root_password }}"
  register: corosync

- name: Show each node's link0 address
  ansible.builtin.debug:
    msg: "{{ corosync.nodes | items2dict(key_name='name', value_name='ring0_addr') }}"
'''

RETURN = r'''
clustered:
  description: Whether the node is in a cluster.
  type: bool
  returned: always
  sample: true
cluster_name:
  description: Name of the cluster. Null on a standalone node.
  type: str
  returned: always
  sample: starbase
nodes:
  description:
    - Corosync node list, sorted by node ID, as C(GET /cluster/config/nodes) returns it.
    - Link addresses are C(ring0_addr) for C(link0), C(ring1_addr) for C(link1) and so on.
    - PVE returns C(nodeid) and C(quorum_votes) as strings.
  type: list
  elements: dict
  returned: always
  sample:
    - name: pve1
      node: pve1
      nodeid: "1"
      quorum_votes: "1"
      ring0_addr: 10.10.10.11
totem:
  description: Corosync totem settings, as C(GET /cluster/config/totem) returns them.
  type: dict
  returned: always
  sample:
    cluster_name: starbase
    config_version: "3"
    interface:
      "0":
        linknumber: "0"
    ip_version: ipv4-6
    link_mode: passive
    secauth: "on"
    version: "2"
'''

from ansible_collections.stevefulme1.proxmox.plugins.module_utils.proxmox import ProxmoxModule
from ansible_collections.stevefulme1.proxmox.plugins.module_utils import _cluster as cl


def _node_sort_key(node):
    nodeid = cl.as_int(node.get('nodeid'))
    return (nodeid is None, nodeid or 0, node.get('name') or '')


def main():
    proxmox_module = ProxmoxModule(argument_spec=dict(), supports_check_mode=True)
    module = proxmox_module.module
    api = proxmox_module.get_api()

    try:
        status = cl.get_cluster_status(api)
    except Exception as e:
        module.fail_json(msg="Failed to read /cluster/status: {0}".format(e))

    cluster = cl.cluster_entry(status)
    if cluster is None:
        module.exit_json(changed=False, clustered=False, cluster_name=None, nodes=[], totem={})

    try:
        nodes = cl.get_config_nodes(api)
    except Exception as e:
        module.fail_json(msg="Failed to read /cluster/config/nodes: {0}".format(e))
    try:
        totem = api.cluster.config.totem.get() or {}
    except Exception as e:
        module.fail_json(msg="Failed to read /cluster/config/totem: {0}".format(e))
    if not isinstance(totem, dict):
        module.fail_json(msg="Unexpected /cluster/config/totem response: {0!r}".format(totem))

    module.exit_json(changed=False, clustered=True, cluster_name=cluster.get('name'),
                     nodes=sorted(nodes, key=_node_sort_key), totem=totem)


if __name__ == '__main__':
    main()
