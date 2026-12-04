#!/usr/bin/python
# -*- coding: utf-8 -*-

# Copyright: (c) 2026, sfulmer
# GNU General Public License v3.0+ (see COPYING or https://www.gnu.org/licenses/gpl-3.0.txt)

from __future__ import absolute_import, division, print_function
__metaclass__ = type

DOCUMENTATION = r'''
---
module: proxmox_ha_rule_info
short_description: List HA rules on Proxmox VE 9 and later
version_added: "0.3.0"
description:
  - Retrieve the High Availability rules configured on a Proxmox VE cluster.
  - Proxmox VE 9 replaced HA groups with HA rules. C(node-affinity) rules replace group
    node priorities and C(restricted); C(resource-affinity) rules keep resources together or apart.
  - Each rule is returned as the API returns it, for example C(rule), C(type), C(resources),
    C(nodes), C(strict), C(affinity), C(disable) and C(comment).
  - This is an info module and does not make any changes.
  - On Proxmox VE 8 and earlier the rules endpoint does not exist; use
    M(stevefulme1.proxmox.proxmox_ha_group_info) there.
author:
  - Steve Fulmer (@stevefulme1)
options:
  rule:
    description:
      - ID of a single rule to return.
      - If the rule does not exist, RV(rules) is an empty list.
    type: str
  type:
    description:
      - Only return rules of this type.
    type: str
    choices: ['node-affinity', 'resource-affinity']
extends_documentation_fragment:
  - stevefulme1.proxmox.proxmox
'''

EXAMPLES = r'''
- name: List all HA rules
  stevefulme1.proxmox.proxmox_ha_rule_info:
    api_host: proxmox.example.com
    api_user: root@pam
    api_password: secret
  register: ha_rules

- name: List only node-affinity rules
  stevefulme1.proxmox.proxmox_ha_rule_info:
    api_host: proxmox.example.com
    api_user: root@pam
    api_password: secret
    type: node-affinity

- name: Get one rule
  stevefulme1.proxmox.proxmox_ha_rule_info:
    api_host: proxmox.example.com
    api_user: root@pam
    api_password: secret
    rule: prefer-pve1
'''

RETURN = r'''
rules:
  description:
    - List of HA rules, with each rule's fields as the API returns them.
    - Empty when no rules exist, including on a node that is not in a cluster.
  returned: always
  type: list
  elements: dict
  sample:
    - rule: "prefer-pve1"
      type: "node-affinity"
      resources: "vm:100,vm:101"
      nodes: "pve1:2,pve2:1"
      strict: 0
      disable: 0
      comment: "Keep web VMs on pve1"
    - rule: "keep-apart"
      type: "resource-affinity"
      resources: "vm:200,vm:201"
      affinity: "negative"
'''

from ansible_collections.stevefulme1.proxmox.plugins.module_utils.proxmox import ProxmoxModule


def main():
    proxmox_module = ProxmoxModule(
        argument_spec=dict(
            rule=dict(type='str'),
            type=dict(type='str', choices=['node-affinity', 'resource-affinity']),
        ),
        supports_check_mode=True,
    )
    module = proxmox_module.module
    rule_id = module.params['rule']
    rule_type = module.params['type']

    proxmox = proxmox_module.get_api()

    if rule_id:
        try:
            rule = proxmox.cluster.ha.rules(rule_id).get()
        except Exception as e:
            if 'no such ha rule' in str(e):
                rule = None
            else:
                module.fail_json(msg="Failed to get HA rule '{0}': {1}".format(rule_id, str(e)))
        rules = [rule] if rule else []
    else:
        query = {}
        if rule_type:
            query['type'] = rule_type
        try:
            rules = proxmox.cluster.ha.rules.get(**query) or []
        except Exception as e:
            module.fail_json(msg="Failed to list HA rules: {0}".format(str(e)))

    if rule_type:
        rules = [r for r in rules if r.get('type') == rule_type]

    module.exit_json(changed=False, rules=rules)


if __name__ == '__main__':
    main()
