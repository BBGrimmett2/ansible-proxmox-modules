#!/usr/bin/python
# -*- coding: utf-8 -*-
# Copyright: (c) 2026, sfulmer
# GNU General Public License v3.0+ (see COPYING or https://www.gnu.org/licenses/gpl-3.0.txt)
from __future__ import absolute_import, division, print_function
__metaclass__ = type

DOCUMENTATION = r'''
---
module: proxmox_cluster_join
short_description: Join a node to an existing Proxmox VE cluster
description:
  - Join the node given by O(api_host) to the cluster that O(hostname) belongs to,
    using C(POST /cluster/config/join).
  - Joining replaces the node's C(/etc/pve) with the cluster's. It cannot be undone without
    removing the node from the cluster and cleaning it up by hand.
  - If the node is standalone, it joins. If it is already a member of the cluster O(hostname)
    belongs to, nothing changes; the module fails if its C(link0) address differs from the
    requested one, because it never changes an existing membership. If it is in any other
    cluster, the module fails unless O(force=true).
  - After the join request, the module waits until the node is back, reports itself and
    O(hostname) as members of the cluster, and the join task ended C(OK).
version_added: "1.1.0"
author:
  - Steve Fulmer (@stevefulme1)
options:
  hostname:
    description:
      - Hostname or IP address of an existing cluster member.
      - To recognize membership, the module matches it against the members' node names (the short
        name of an FQDN too), their addresses in C(/cluster/status) and their Corosync link addresses.
    type: str
    required: true
  password:
    description:
      - Root password of the existing cluster member O(hostname).
    type: str
    required: true
  fingerprint:
    description:
      - SHA-256 fingerprint of the API certificate of O(hostname), in the form C(AA:BB:...:FF).
      - PVE verifies the member's certificate against it.
      - M(stevefulme1.proxmox.proxmox_cluster_join_info) run against an existing member returns it,
        as C(join_info.nodelist[].pve_fp) of that member.
    type: str
    required: true
  links:
    description:
      - Corosync link addresses of the joining node.
      - Either a list, where the position is the link number (C(null) skips a link),
        or a dict of link number (V(0) or V(link0)) to address.
      - Each value is a PVE link string, C([address=]<address>[,priority=<n>]).
      - C(link0) is required, so Corosync uses the address you chose rather than one PVE picks.
    type: raw
    required: true
  nodeid:
    description:
      - Corosync node ID for the joining node. PVE picks the next free one when not set.
    type: int
  votes:
    description:
      - Number of quorum votes of the joining node.
    type: int
  cluster_name:
    description:
      - Expected name of the cluster.
      - When set, the module also fails if the node is in a cluster with another name, and
        waits for this name after joining.
    type: str
  timeout:
    description:
      - Seconds to wait, after the join request, for the node to come back as a cluster member.
    type: int
    default: 600
  force:
    description:
      - Join even if the node is already in another cluster (passes C(force=1) to PVE, which then
        also ignores an existing cluster configuration, authentication key or guests on the node).
      - B(Dangerous.) This throws away the node's current cluster configuration and can leave both
        clusters damaged. Only use it on a node you have removed from its old cluster.
      - It does not skip the membership check. A node that is already in the cluster of O(hostname)
        still reports no change.
    type: bool
    default: false
notes:
  - Joining restarts C(pve-cluster) and C(pveproxy) on the joining node, so the API connection drops
    while the join runs. The module reconnects and keeps polling until O(timeout).
  - After the join the node uses the cluster's authentication key and user database, so API tokens
    that existed only on the joining node stop working. Use O(api_user=root@pam) with O(api_password),
    or a token that also exists in the cluster.
  - After the join the node's C(pve-ssl.pem) is signed by the cluster CA. With O(validate_certs=true),
    the controller must trust that CA (or the node must use a custom C(pveproxy-ssl.pem)).
  - Supports check mode. In check mode the module reads the cluster status and reports what would
    happen, without joining.
extends_documentation_fragment:
  - stevefulme1.proxmox.proxmox
'''

EXAMPLES = r'''
- name: Read the fingerprint of an existing member
  stevefulme1.proxmox.proxmox_cluster_join_info:
    api_host: pve1.example.com
    api_user: root@pam
    api_password: "{{ vault_root_password }}"
  register: join_info

- name: Join pve2 to the cluster of pve1
  stevefulme1.proxmox.proxmox_cluster_join:
    api_host: pve2.example.com
    api_user: root@pam
    api_password: "{{ vault_root_password }}"
    hostname: pve1.example.com
    password: "{{ vault_root_password }}"
    fingerprint: "{{ (join_info.join_info.nodelist | selectattr('name', 'equalto', 'pve1') | first).pve_fp }}"
    cluster_name: starbase
    links:
      - 10.10.10.12
'''

RETURN = r'''
cluster_name:
  description: Name of the cluster the node is in.
  type: str
  returned: success
  sample: starbase
nodeid:
  description: Corosync node ID of the node. Null in check mode.
  type: int
  returned: success
  sample: 2
links:
  description: Link addresses of the node, by link name.
  type: dict
  returned: success
  sample: {"link0": "10.10.10.12"}
quorate:
  description: Whether the cluster has quorum, from C(/cluster/status). Null in check mode for a standalone node.
  type: bool
  returned: success
  sample: true
upid:
  description: ID of the join task. Null when the node did not join.
  type: str
  returned: success
  sample: "UPID:pve2:00003B1F:00021C44:6755C2A0:clusterjoin::root@pam:"
cluster_status_before:
  description: C(GET /cluster/status) on the joining node before the join.
  type: list
  elements: dict
  returned: always
cluster_status:
  description: C(GET /cluster/status) on the joining node after the join (the same as RV(cluster_status_before) when nothing changed).
  type: list
  elements: dict
  returned: success
msg:
  description: What happened.
  type: str
  returned: always
'''

from ansible_collections.stevefulme1.proxmox.plugins.module_utils.proxmox import ProxmoxModule
from ansible_collections.stevefulme1.proxmox.plugins.module_utils import _cluster as cl


def _bool(value):
    return None if value is None else bool(cl.as_int(value))


def _read_config_nodes(module, api):
    try:
        return cl.get_config_nodes(api)
    except Exception as e:
        module.fail_json(msg="Failed to read /cluster/config/nodes: {0}".format(e))


def main():
    proxmox_module = ProxmoxModule(
        argument_spec=dict(
            hostname=dict(type='str', required=True),
            password=dict(type='str', required=True, no_log=True),
            fingerprint=dict(type='str', required=True),
            links=dict(type='raw', required=True),
            nodeid=dict(type='int'),
            votes=dict(type='int'),
            cluster_name=dict(type='str'),
            timeout=dict(type='int', default=600),
            force=dict(type='bool', default=False),
        ),
        supports_check_mode=True,
    )
    module = proxmox_module.module
    params = module.params
    hostname = params['hostname']
    wanted_name = params['cluster_name']

    error = cl.validate_fingerprint(params['fingerprint'])
    links, links_error = cl.normalize_links(params['links'])
    error = error or links_error
    if wanted_name is not None:
        error = error or cl.validate_cluster_name(wanted_name)
    for option in ('nodeid', 'votes'):
        if params[option] is not None and params[option] < 1:
            error = error or '{0} must be 1 or more'.format(option)
    if error:
        module.fail_json(msg=error)

    wanted_link0 = cl.link_address(links[0])
    api = proxmox_module.get_api()
    try:
        before = cl.get_cluster_status(api)
    except Exception as e:
        module.fail_json(msg="Failed to read /cluster/status: {0}".format(e))

    local = cl.local_node_entry(before) or {}
    node_name = local.get('name')
    cluster = cl.cluster_entry(before)

    if cluster is not None:
        config_nodes = _read_config_nodes(module, api)
        current_name = cluster.get('name')
        member = cl.is_member(hostname, before, config_nodes) and wanted_name in (None, current_name)
        if member:
            current_links = cl.config_node_links(cl.find_config_node(config_nodes, node_name))
            result = dict(cluster_name=current_name, nodeid=cl.as_int(local.get('nodeid')), links=current_links,
                          quorate=_bool(cluster.get('quorate')), upid=None,
                          cluster_status_before=before, cluster_status=before)
            if str(current_links.get('link0', '')).lower() != wanted_link0:
                module.fail_json(
                    msg="Node '{0}' is already in cluster '{1}' with {2}, but its link0 is '{3}', not '{4}'. "
                        "This module does not change an existing membership.".format(
                            node_name, current_name, hostname, current_links.get('link0'), wanted_link0),
                    **result)
            module.exit_json(
                changed=False,
                msg="Node '{0}' is already in cluster '{1}' with {2}.".format(node_name, current_name, hostname),
                **result)
        if not params['force']:
            module.fail_json(
                msg="Node '{0}' is already in cluster '{1}', which {2}. Nothing was changed. Use force=true only "
                    "if the node has been removed from that cluster.".format(
                        node_name, current_name,
                        "is not named '{0}'".format(wanted_name) if wanted_name not in (None, current_name)
                        else "does not include {0}".format(hostname)),
                cluster_status_before=before)
        module.warn("force=true: node '{0}' leaves its current cluster '{1}' configuration behind to join the "
                    "cluster of {2}.".format(node_name, current_name, hostname))

    if module.check_mode:
        module.exit_json(
            changed=True, msg="Would join node '{0}' to the cluster of {1}.".format(node_name, hostname),
            cluster_name=wanted_name, nodeid=params['nodeid'], links=cl.link_addresses(links), quorate=None,
            upid=None, cluster_status_before=before, cluster_status=before)

    post = dict(hostname=hostname, password=params['password'], fingerprint=params['fingerprint'])
    post.update(cl.link_params(links))
    for option in ('nodeid', 'votes'):
        if params[option] is not None:
            post[option] = params[option]
    if params['force']:
        post['force'] = 1
    try:
        upid = api.cluster.config.join.post(**post)
        task_node = cl.upid_node(upid)
    except Exception as e:
        module.fail_json(msg="Failed to join the cluster of {0}: {1}".format(hostname, e),
                         cluster_status_before=before)

    state = dict(status=None, task=None)

    def joined(api):
        task = None
        try:
            task = api.nodes(task_node).tasks(upid).status.get()
        except Exception:
            task = None
        if isinstance(task, dict):
            state['task'] = task
            if task.get('status') == 'stopped' and task.get('exitstatus') != 'OK':
                return 'failed'
        status = cl.get_cluster_status(api)
        state['status'] = status
        if isinstance(task, dict) and task.get('status') != 'stopped':
            return None
        entry = cl.cluster_entry(status)
        me = cl.local_node_entry(status) or {}
        if entry is None or me.get('name') != node_name:
            return None
        if wanted_name is not None and entry.get('name') != wanted_name:
            return None
        # hostname may be a management address that only /cluster/config/nodes lists.
        if not cl.is_member(hostname, status) and not cl.is_member(hostname, status, cl.get_config_nodes(api)):
            return None
        return 'joined'

    outcome, last_error = cl.poll(proxmox_module, cl._now() + params['timeout'], joined)
    result = dict(upid=upid, cluster_status_before=before, cluster_status=state['status'])

    if outcome == 'failed':
        module.fail_json(
            msg="Join task {0} failed: {1}".format(upid, state['task'].get('exitstatus', 'unknown')),
            task=state['task'], log=cl.task_log_tail(proxmox_module, upid), **result)
    if outcome is None:
        module.fail_json(
            msg="Node '{0}' did not come back as a member of the cluster of {1} within {2}s{3}".format(
                node_name, hostname, params['timeout'], ': {0}'.format(last_error) if last_error else '.'),
            task=state['task'], log=cl.task_log_tail(proxmox_module, upid), **result)

    after = state['status']
    entry = cl.cluster_entry(after)
    me = cl.local_node_entry(after) or {}
    result.update(cluster_name=entry.get('name'), nodeid=cl.as_int(me.get('nodeid')),
                  quorate=_bool(entry.get('quorate')), links=cl.link_addresses(links))
    try:
        result['links'] = cl.config_node_links(
            cl.find_config_node(cl.get_config_nodes(proxmox_module.get_api()), node_name))
    except Exception as e:
        module.warn("Joined the cluster, but could not read /cluster/config/nodes: {0}".format(e))

    module.exit_json(
        changed=True, msg="Node '{0}' joined cluster '{1}' via {2}.".format(node_name, entry.get('name'), hostname),
        **result)


if __name__ == '__main__':
    main()
