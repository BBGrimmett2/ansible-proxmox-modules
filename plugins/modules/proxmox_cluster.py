#!/usr/bin/python
# -*- coding: utf-8 -*-
# Copyright: (c) 2026, sfulmer
# GNU General Public License v3.0+ (see COPYING or https://www.gnu.org/licenses/gpl-3.0.txt)
from __future__ import absolute_import, division, print_function
__metaclass__ = type

DOCUMENTATION = r'''
---
module: proxmox_cluster
short_description: Create a Proxmox VE cluster
description:
  - Create a new Proxmox VE cluster on the node given by O(api_host), using C(POST /cluster/config).
  - The module waits for the cluster creation task to finish and fails with the task's exit status
    and the end of its log if it does not end C(OK).
  - If the node is already in a cluster with the requested name, nothing changes. The module fails
    if that cluster's O(links) C(link0) address or the node's O(nodeid) differ from the requested
    ones, because it never changes an existing cluster.
  - If the node is in a cluster with a different name, the module fails without changing anything.
  - Add further nodes with M(stevefulme1.proxmox.proxmox_cluster_join).
version_added: "1.2.0"
author:
  - Steve Fulmer (@stevefulme1)
options:
  cluster_name:
    description:
      - Name of the cluster.
      - 1 to 15 letters, digits and hyphens, not starting or ending with a hyphen.
    type: str
    required: true
  links:
    description:
      - Corosync link addresses of this node.
      - Either a list, where the position is the link number (C(null) skips a link),
        or a dict of link number (V(0) or V(link0)) to address.
      - Each value is a PVE link string, C([address=]<address>[,priority=<n>]).
      - C(link0) is required. Up to 8 links (C(link0) to C(link7)).
    type: raw
    required: true
  nodeid:
    description:
      - Corosync node ID of this node. PVE picks one when not set.
    type: int
  votes:
    description:
      - Number of quorum votes of this node.
    type: int
  state:
    description:
      - Only V(present) is supported. Removing a cluster is not supported by the PVE API.
    type: str
    choices: [present]
    default: present
  timeout:
    description:
      - Seconds to wait for the cluster creation task to finish and the cluster to appear in
        C(/cluster/status).
    type: int
    default: 300
notes:
  - Creating a cluster restarts C(corosync) and C(pve-cluster) on the node. The module reconnects
    and keeps polling while the API is briefly unavailable.
  - Supports check mode. In check mode the module reads the cluster status and reports what
    would happen, without creating anything.
extends_documentation_fragment:
  - stevefulme1.proxmox.proxmox
'''

EXAMPLES = r'''
- name: Create the cluster on the first node
  stevefulme1.proxmox.proxmox_cluster:
    api_host: pve1.example.com
    api_user: root@pam
    api_password: "{{ vault_root_password }}"
    cluster_name: starbase
    links:
      - 10.10.10.11

- name: Create a cluster with two Corosync links and a fixed node ID
  stevefulme1.proxmox.proxmox_cluster:
    api_host: pve1.example.com
    api_user: root@pam
    api_password: "{{ vault_root_password }}"
    cluster_name: starbase
    nodeid: 1
    links:
      0: 10.10.10.11
      1: "10.20.20.11,priority=10"
'''

RETURN = r'''
cluster_name:
  description: Name of the cluster the node is in.
  type: str
  returned: success
  sample: starbase
nodeid:
  description: Corosync node ID of the node. Null in check mode when PVE would pick it.
  type: int
  returned: success
  sample: 1
links:
  description: Link addresses of the node, by link name.
  type: dict
  returned: success
  sample: {"link0": "10.10.10.11"}
upid:
  description: ID of the cluster creation task. Null when nothing was created.
  type: str
  returned: success
  sample: "UPID:pve1:00002A3C:0001F2B7:6755C0D4:clustercreate:starbase:root@pam:"
cluster_status:
  description: C(GET /cluster/status) after the change (before it, in check mode).
  type: list
  elements: dict
  returned: always
msg:
  description: What happened.
  type: str
  returned: always
'''

from ansible_collections.stevefulme1.proxmox.plugins.module_utils.proxmox import ProxmoxModule
from ansible_collections.stevefulme1.proxmox.plugins.module_utils import _cluster as cl


def _current_links(module, api, node_name):
    try:
        entry = cl.find_config_node(cl.get_config_nodes(api), node_name)
    except Exception as e:
        module.fail_json(msg="Failed to read /cluster/config/nodes: {0}".format(e))
    return cl.config_node_links(entry)


def main():
    proxmox_module = ProxmoxModule(
        argument_spec=dict(
            cluster_name=dict(type='str', required=True),
            links=dict(type='raw', required=True),
            nodeid=dict(type='int'),
            votes=dict(type='int'),
            state=dict(type='str', default='present', choices=['present']),
            timeout=dict(type='int', default=300),
        ),
        supports_check_mode=True,
    )
    module = proxmox_module.module
    params = module.params
    name = params['cluster_name']

    error = cl.validate_cluster_name(name)
    links, links_error = cl.normalize_links(params['links'])
    error = error or links_error
    for option in ('nodeid', 'votes'):
        if params[option] is not None and params[option] < 1:
            error = error or '{0} must be 1 or more'.format(option)
    if error:
        module.fail_json(msg=error)

    wanted_link0 = cl.link_address(links[0])
    api = proxmox_module.get_api()
    try:
        status = cl.get_cluster_status(api)
    except Exception as e:
        module.fail_json(msg="Failed to read /cluster/status: {0}".format(e))

    cluster = cl.cluster_entry(status)
    local = cl.local_node_entry(status) or {}

    if cluster is not None:
        if cluster.get('name') != name:
            module.fail_json(
                msg="Node '{0}' is already in cluster '{1}', not '{2}'. Nothing was changed.".format(
                    local.get('name'), cluster.get('name'), name),
                cluster_status=status)
        nodeid = cl.as_int(local.get('nodeid'))
        current_links = _current_links(module, api, local.get('name'))
        problems = []
        if str(current_links.get('link0', '')).lower() != wanted_link0:
            problems.append("link0 is '{0}', not '{1}'".format(current_links.get('link0'), wanted_link0))
        if params['nodeid'] is not None and nodeid != params['nodeid']:
            problems.append("nodeid is {0}, not {1}".format(nodeid, params['nodeid']))
        if problems:
            module.fail_json(
                msg="Node '{0}' is already in cluster '{1}', but its {2}. This module does not change an "
                    "existing cluster.".format(local.get('name'), name, ' and its '.join(problems)),
                cluster_name=name, nodeid=nodeid, links=current_links, cluster_status=status)
        module.exit_json(
            changed=False, msg="Node '{0}' is already in cluster '{1}'.".format(local.get('name'), name),
            cluster_name=name, nodeid=nodeid, links=current_links, upid=None, cluster_status=status)

    if module.check_mode:
        module.exit_json(
            changed=True, msg="Would create cluster '{0}' on node '{1}'.".format(name, local.get('name')),
            cluster_name=name, nodeid=params['nodeid'], links=cl.link_addresses(links), upid=None,
            cluster_status=status)

    post = dict(clustername=name)
    post.update(cl.link_params(links))
    for option in ('nodeid', 'votes'):
        if params[option] is not None:
            post[option] = params[option]
    try:
        upid = api.cluster.config.post(**post)
        cl.upid_node(upid)
    except Exception as e:
        module.fail_json(msg="Failed to create cluster '{0}': {1}".format(name, e), cluster_status=status)

    result = dict(cluster_name=name, upid=upid, links=cl.link_addresses(links), nodeid=params['nodeid'])
    deadline = cl._now() + params['timeout']

    task, last_error = cl.poll(proxmox_module, deadline, cl.task_status_probe(upid))
    if task is None:
        module.fail_json(
            msg="Timed out after {0}s waiting for cluster creation task {1}{2}".format(
                params['timeout'], upid, ': {0}'.format(last_error) if last_error else '.'),
            log=cl.task_log_tail(proxmox_module, upid),
            cluster_status=status, **result)
    if task.get('exitstatus') != 'OK':
        module.fail_json(
            msg="Cluster creation task {0} failed: {1}".format(upid, task.get('exitstatus', 'unknown')),
            task=task, log=cl.task_log_tail(proxmox_module, upid), cluster_status=status, **result)

    def created(api):
        after = cl.get_cluster_status(api)
        entry = cl.cluster_entry(after)
        if entry is not None and entry.get('name') == name:
            return after
        return None

    after, last_error = cl.poll(proxmox_module, deadline, created)
    if after is None:
        module.fail_json(
            msg="Cluster creation task {0} ended OK, but cluster '{1}' did not appear in /cluster/status within "
                "{2}s{3}".format(upid, name, params['timeout'], ': {0}'.format(last_error) if last_error else '.'),
            cluster_status=status, **result)

    local = cl.local_node_entry(after) or {}
    result['nodeid'] = cl.as_int(local.get('nodeid'))
    try:
        result['links'] = cl.config_node_links(
            cl.find_config_node(cl.get_config_nodes(proxmox_module.get_api()), local.get('name')))
    except Exception as e:
        module.warn("Created the cluster, but could not read /cluster/config/nodes: {0}".format(e))

    module.exit_json(
        changed=True, msg="Created cluster '{0}' on node '{1}'.".format(name, local.get('name')),
        cluster_status=after, **result)


if __name__ == '__main__':
    main()
