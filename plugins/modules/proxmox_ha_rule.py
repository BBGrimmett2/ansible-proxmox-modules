#!/usr/bin/python
# -*- coding: utf-8 -*-

# Copyright: (c) 2026, sfulmer
# GNU General Public License v3.0+ (see COPYING or https://www.gnu.org/licenses/gpl-3.0.txt)

from __future__ import absolute_import, division, print_function
__metaclass__ = type

DOCUMENTATION = r'''
---
module: proxmox_ha_rule
short_description: Manage HA rules on Proxmox VE 9 and later
version_added: "0.3.0"
description:
  - Create, change or remove High Availability rules with C(/cluster/ha/rules).
  - Proxmox VE 9 replaced HA groups with HA rules. C(node-affinity) rules say which nodes
    resources prefer (with priorities) and whether they may run elsewhere (O(strict)).
    C(resource-affinity) rules keep resources together (C(positive)) or apart (C(negative)).
  - O(resources) and O(nodes) are compared as sets, so the order the API returns them in is
    never a change. A node without a priority has priority C(0), as in Proxmox VE.
  - Options that are not set are left as they are on an existing rule. To remove the
    comment, set O(comment) to an empty string; the module then uses the API's C(delete) parameter.
  - Updates send the rule's C(digest), so a rule changed by someone else since it was read
    makes the update fail instead of being overwritten.
  - The type of an existing rule can't be changed. The module fails, without changing
    anything, when O(type) differs from the existing rule's type; remove the rule and create it again.
  - On Proxmox VE 8 and earlier the rules endpoint does not exist; use
    M(stevefulme1.proxmox.proxmox_ha_group) there.
author:
  - Steve Fulmer (@stevefulme1)
options:
  rule:
    description:
      - ID of the rule.
    type: str
    required: true
  type:
    description:
      - The rule type. Required to create a rule.
    type: str
    choices: ['node-affinity', 'resource-affinity']
  resources:
    description:
      - HA resource IDs the rule applies to, for example C(vm:100) or C(ct:200).
      - Required to create a rule. C(resource-affinity) rules need at least two.
    type: list
    elements: str
  nodes:
    description:
      - Nodes of a C(node-affinity) rule.
      - Either a list of node names, each optionally with a priority (C(pve1) or C(pve1:2)),
        or a dict of node name to priority.
      - Higher priorities are preferred. A node without a priority has priority C(0).
      - Required to create a C(node-affinity) rule; not valid for C(resource-affinity).
    type: raw
  strict:
    description:
      - For C(node-affinity) rules, whether the resources may only run on O(nodes).
      - Proxmox VE's default is C(false).
    type: bool
  affinity:
    description:
      - C(positive) keeps the resources together (or on O(nodes)), C(negative) keeps them apart
        (or away from O(nodes)).
      - Required to create a C(resource-affinity) rule.
    type: str
    choices: ['positive', 'negative']
  disable:
    description:
      - Whether the rule is disabled. Proxmox VE's default is C(false).
    type: bool
  comment:
    description:
      - Description of the rule. An empty string removes it.
    type: str
  state:
    description:
      - Whether the rule should exist.
    type: str
    choices: ['present', 'absent']
    default: present
extends_documentation_fragment:
  - stevefulme1.proxmox.proxmox
'''

EXAMPLES = r'''
- name: Prefer pve1 for the web VMs, fall back to pve2
  stevefulme1.proxmox.proxmox_ha_rule:
    api_host: proxmox.example.com
    api_user: root@pam
    api_password: secret
    rule: prefer-pve1
    type: node-affinity
    resources: ["vm:100", "vm:101"]
    nodes:
      pve1: 2
      pve2: 1
    strict: false
    comment: Keep web VMs on pve1

- name: Keep the two database VMs on different nodes
  stevefulme1.proxmox.proxmox_ha_rule:
    api_host: proxmox.example.com
    api_user: root@pam
    api_password: secret
    rule: db-apart
    type: resource-affinity
    resources: ["vm:200", "vm:201"]
    affinity: negative

- name: Remove a rule
  stevefulme1.proxmox.proxmox_ha_rule:
    api_host: proxmox.example.com
    api_user: root@pam
    api_password: secret
    rule: db-apart
    state: absent
'''

RETURN = r'''
rule:
  description:
    - The rule after the run, normalized. Empty when it does not exist.
    - In check mode, the rule as it would be.
  returned: always
  type: dict
  sample:
    rule: prefer-pve1
    type: node-affinity
    resources: ["vm:100", "vm:101"]
    nodes: {"pve1": 2, "pve2": 1}
    strict: false
    disable: false
    comment: Keep web VMs on pve1
diff:
  description: The normalized rule before and after the run.
  returned: always
  type: dict
  contains:
    before:
      description: The rule before the run; empty if it did not exist.
      type: dict
    after:
      description: The rule after the run; empty if it was removed.
      type: dict
'''

import copy

from ansible_collections.stevefulme1.proxmox.plugins.module_utils import _cluster as cl
from ansible_collections.stevefulme1.proxmox.plugins.module_utils.proxmox import ProxmoxModule

NOT_FOUND = 'no such ha rule'
BOOL_OPTIONS = ('strict', 'disable')


def parse_nodes(value):
    """Node list from the API or the 'nodes' option as {name: priority or None}.

    Returns (nodes, error). A priority of None means none was given.
    """
    if value is None:
        return None, None
    nodes = {}
    if isinstance(value, dict):
        items = []
        for name, priority in value.items():
            items.append((str(name).strip(), priority))
    else:
        items = []
        for entry in cl.split_list(value):
            name, sep, priority = entry.partition(':')
            items.append((name.strip(), priority.strip() if sep else None))
    for name, priority in items:
        if not name:
            return None, 'nodes contains an empty node name'
        if priority is not None and priority != '':
            try:
                priority = int(priority)
            except (TypeError, ValueError):
                return None, "priority of node '{0}' must be an integer, got '{1}'".format(name, priority)
            if priority < 0:
                return None, "priority of node '{0}' must not be negative".format(name)
        else:
            priority = None
        if name in nodes:
            return None, "node '{0}' is given more than once".format(name)
        nodes[name] = priority
    return nodes, None


def effective_nodes(nodes):
    """{name: priority} with the PVE default priority 0 filled in."""
    if nodes is None:
        return None
    return dict((name, 0 if pri is None else pri) for name, pri in nodes.items())


def nodes_param(nodes):
    return ','.join(name if pri is None else '{0}:{1}'.format(name, pri) for name, pri in sorted(nodes.items()))


def normalize(api_rule):
    """A rule as the API returns it, in the shape the module compares and returns."""
    if not api_rule:
        return {}
    rule = dict(
        rule=api_rule.get('rule'),
        type=api_rule.get('type'),
        resources=sorted(set(cl.split_list(api_rule.get('resources')))),
        disable=cl.pve_bool(api_rule.get('disable')),
        comment=api_rule.get('comment') or '',
    )
    if rule['type'] == 'node-affinity':
        nodes, dummy = parse_nodes(api_rule.get('nodes'))
        rule['nodes'] = effective_nodes(nodes or {})
        rule['strict'] = cl.pve_bool(api_rule.get('strict'))
        # Proxmox VE's default for node-affinity rules; the API may leave it out.
        rule['affinity'] = api_rule.get('affinity') or 'positive'
    else:
        rule['affinity'] = api_rule.get('affinity')
    return rule


def get_rule(module, api, rule_id):
    try:
        return api.cluster.ha.rules(rule_id).get()
    except Exception as e:
        if NOT_FOUND in str(e):
            return None
        module.fail_json(msg="Failed to read HA rule '{0}': {1}".format(rule_id, e))


def main():
    proxmox_module = ProxmoxModule(
        argument_spec=dict(
            rule=dict(type='str', required=True),
            type=dict(type='str', choices=['node-affinity', 'resource-affinity']),
            resources=dict(type='list', elements='str'),
            nodes=dict(type='raw'),
            strict=dict(type='bool'),
            affinity=dict(type='str', choices=['positive', 'negative']),
            disable=dict(type='bool'),
            comment=dict(type='str'),
            state=dict(type='str', default='present', choices=['present', 'absent']),
        ),
        supports_check_mode=True,
    )
    module = proxmox_module.module
    params = module.params
    rule_id = params['rule']

    nodes, error = parse_nodes(params['nodes'])
    if error:
        module.fail_json(msg=error)
    if params['nodes'] is not None and not nodes:
        module.fail_json(msg='nodes must name at least one node')
    resources = None
    if params['resources'] is not None:
        resources = sorted(set(r.strip() for r in params['resources'] if r and r.strip()))
        if not resources:
            module.fail_json(msg='resources must name at least one HA resource')

    api = proxmox_module.get_api()
    existing = get_rule(module, api, rule_id)
    before = normalize(existing)

    if params['state'] == 'absent':
        if existing is None:
            module.exit_json(changed=False, rule={}, diff=dict(before={}, after={}))
        if not module.check_mode:
            try:
                api.cluster.ha.rules(rule_id).delete()
            except Exception as e:
                module.fail_json(msg="Failed to remove HA rule '{0}': {1}".format(rule_id, e))
        module.exit_json(changed=True, rule={}, diff=dict(before=before, after={}))

    rule_type = params['type']
    if existing is not None:
        if rule_type and rule_type != existing.get('type'):
            module.fail_json(
                msg="HA rule '{0}' is a {1} rule; its type can't be changed to {2}. Remove the rule and create "
                    "it again.".format(rule_id, existing.get('type'), rule_type),
                rule=before)
        rule_type = existing.get('type')
    elif not rule_type:
        module.fail_json(msg="type is required to create HA rule '{0}'".format(rule_id))

    if rule_type == 'resource-affinity':
        if params['nodes'] is not None:
            module.fail_json(msg='nodes is only valid for node-affinity rules')
        if params['strict'] is not None:
            module.fail_json(msg='strict is only valid for node-affinity rules')

    if existing is None:
        missing = [name for name, value in (('resources', resources), ('nodes', nodes)) if not value]
        if rule_type == 'resource-affinity':
            missing = [m for m in missing if m != 'nodes']
            if not params['affinity']:
                missing.append('affinity')
        if missing:
            module.fail_json(msg="Creating {0} rule '{1}' requires: {2}".format(rule_type, rule_id, ', '.join(missing)))
        if rule_type == 'resource-affinity' and len(resources) < 2:
            module.fail_json(msg='A resource-affinity rule needs at least two resources')

        post = dict(rule=rule_id, type=rule_type, resources=','.join(resources))
        if rule_type == 'node-affinity':
            post['nodes'] = nodes_param(nodes)
        for key in BOOL_OPTIONS:
            if params[key] is not None:
                post[key] = int(params[key])
        if params['affinity']:
            post['affinity'] = params['affinity']
        if params['comment']:
            post['comment'] = params['comment']
        after = normalize(post)
        if not module.check_mode:
            try:
                api.cluster.ha.rules.post(**post)
            except Exception as e:
                module.fail_json(msg="Failed to create HA rule '{0}': {1}".format(rule_id, e))
        module.exit_json(changed=True, rule=after, diff=dict(before={}, after=after))

    # Update an existing rule: send only what differs.
    after = copy.deepcopy(before)
    put = {}
    delete = []
    if resources is not None and resources != before['resources']:
        put['resources'] = ','.join(resources)
        after['resources'] = resources
    if nodes is not None and effective_nodes(nodes) != before.get('nodes'):
        put['nodes'] = nodes_param(nodes)
        after['nodes'] = effective_nodes(nodes)
    for key in BOOL_OPTIONS:
        if params[key] is not None and params[key] != before.get(key, False):
            put[key] = int(params[key])
            after[key] = params[key]
    if params['affinity'] and params['affinity'] != before.get('affinity'):
        put['affinity'] = params['affinity']
        after['affinity'] = params['affinity']
    if params['comment'] is not None and params['comment'] != before['comment']:
        if params['comment']:
            put['comment'] = params['comment']
        else:
            delete.append('comment')
        after['comment'] = params['comment']

    if not put and not delete:
        module.exit_json(changed=False, rule=before, diff=dict(before=before, after=before))

    if rule_type == 'resource-affinity' and len(after['resources']) < 2:
        module.fail_json(msg='A resource-affinity rule needs at least two resources')

    if not module.check_mode:
        # The update schema takes the type (ha-manager rules set <type> <rule>).
        put['type'] = rule_type
        if delete:
            put['delete'] = ','.join(delete)
        if existing.get('digest'):
            put['digest'] = existing['digest']
        try:
            api.cluster.ha.rules(rule_id).put(**put)
        except Exception as e:
            module.fail_json(msg="Failed to update HA rule '{0}': {1}".format(rule_id, e), rule=before)
    module.exit_json(changed=True, rule=after, diff=dict(before=before, after=after))


if __name__ == '__main__':
    main()
