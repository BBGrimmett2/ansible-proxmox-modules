#!/usr/bin/python
# -*- coding: utf-8 -*-
# Copyright: (c) 2026, sfulmer
# GNU General Public License v3.0+ (see COPYING or https://www.gnu.org/licenses/gpl-3.0.txt)

from __future__ import absolute_import, division, print_function
__metaclass__ = type

DOCUMENTATION = r'''
---
module: proxmox_replication_info
short_description: List storage replication jobs on a Proxmox VE cluster
version_added: "0.3.0"
description:
  - List storage replication jobs via the C(/cluster/replication) API endpoint.
  - When O(node) is given, the replication state of the jobs that run on that
    node (C(/nodes/{node}/replication)) is attached to each job as C(status).
  - This is an info module and does not make any changes.
options:
  node:
    description:
      - Node whose replication job state is added to the result.
      - Replication jobs run on the node that currently hosts the guest, so
        only jobs whose source is this node get a C(status).
    type: str
  rep_id:
    description: Only return the job with this ID, for example C(100-0).
    type: str
author:
  - Steve Fulmer (@stevefulme1)
extends_documentation_fragment:
  - stevefulme1.proxmox.proxmox
'''

EXAMPLES = r'''
- name: List all replication jobs
  stevefulme1.proxmox.proxmox_replication_info:
    api_host: pve1.example.com
    api_user: root@pam
    api_password: secret
  register: replication

- name: List replication jobs with their state on pve1
  stevefulme1.proxmox.proxmox_replication_info:
    api_host: pve1.example.com
    api_user: root@pam
    api_password: secret
    node: pve1
  register: replication_pve1
'''

RETURN = r'''
jobs:
  description: Replication jobs from the cluster configuration.
  returned: success
  type: list
  elements: dict
  sample:
    - id: "100-0"
      guest: 100
      jobnum: 0
      target: pve2
      schedule: "*/15"
      type: local
      status:
        last_sync: 1764554400
        next_sync: 1764555300
        fail_count: 0
        duration: 3.2
'''

from ansible_collections.stevefulme1.proxmox.plugins.module_utils.proxmox import ProxmoxModule


def main():
    proxmox_module = ProxmoxModule(
        argument_spec=dict(
            node=dict(type='str'),
            rep_id=dict(type='str'),
        ),
        supports_check_mode=True,
    )
    module = proxmox_module.module
    proxmox = proxmox_module.get_api()

    node = module.params['node']
    rep_id = module.params['rep_id']

    try:
        jobs = proxmox.cluster.replication.get() or []
    except Exception as e:
        module.fail_json(msg="Failed to list replication jobs: {0}".format(e))

    if rep_id:
        jobs = [job for job in jobs if job.get('id') == rep_id]

    if node:
        try:
            states = proxmox.nodes(node).replication.get() or []
        except Exception as e:
            module.fail_json(msg="Failed to get replication state on node '{0}': {1}".format(node, e))
        state_by_id = dict((s.get('id'), s) for s in states)
        for job in jobs:
            if job.get('id') in state_by_id:
                job['status'] = state_by_id[job.get('id')]

    module.exit_json(changed=False, jobs=jobs)


if __name__ == '__main__':
    main()
