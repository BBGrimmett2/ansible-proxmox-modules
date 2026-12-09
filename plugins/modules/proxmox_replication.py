#!/usr/bin/python
# -*- coding: utf-8 -*-

# Copyright: (c) 2026, sfulmer
# GNU General Public License v3.0+ (see COPYING or https://www.gnu.org/licenses/gpl-3.0.txt)

from __future__ import absolute_import, division, print_function
__metaclass__ = type

DOCUMENTATION = r'''
---
module: proxmox_replication
short_description: Manage storage replication jobs in Proxmox VE
description:
  - Create, update, and delete storage replication jobs in a Proxmox VE cluster.
  - Options that are not set are left as they are on an existing job.
version_added: "1.0.0"
author:
  - Steve Fulmer (@stevefulme1)
options:
  rep_id:
    description:
      - The replication job ID in the format C(VMID-JOBNUM) (e.g. C(100-0)).
    type: str
    required: true
  target:
    description:
      - The target node for replication.
      - Proxmox VE can't change the target of an existing job (it is a fixed option). When it
        differs from the existing job's target the module fails without changing anything;
        remove the job and create it again.
    type: str
    required: true
  schedule:
    description:
      - Replication schedule as a Proxmox VE calendar event, for example C(*/15) or C(mon..fri 22:00).
      - When unset, a new job gets Proxmox VE's default C(*/15) and an existing job keeps its schedule.
    type: str
  rate:
    description:
      - Rate limit in MB/s (megabytes per second) for the replication job. Proxmox VE's minimum is 1.
      - Compared as a number, so C(10) and C(10.0) are the same.
      - C(0) removes the limit from an existing job.
    type: float
  comment:
    description:
      - A description or comment for the replication job.
      - An empty string removes the comment from an existing job.
    type: str
  disable:
    description:
      - Whether to disable the replication job.
    type: bool
  remove_job:
    description:
      - With O(state=absent), what happens to the replicated data on the target.
      - The module maps it to the C(keep) parameter of C(DELETE /cluster/replication/{id}).
        C(local) sends C(keep=1), so the job removes its local replication snapshots but keeps the
        replicated volumes on the target. C(full) sends C(keep=0), so the job also removes the replicated
        volumes on the target. Unset sends no C(keep), which is Proxmox VE's default C(keep=0), the same as C(full).
      - Proxmox VE marks the job for removal (its C(remove_job) property) and the replication runner
        removes it in the background, so the job can stay listed for a short time.
    type: str
    choices:
      - local
      - full
  state:
    description:
      - Whether the replication job should be present or absent.
    type: str
    default: present
    choices:
      - present
      - absent
extends_documentation_fragment:
  - stevefulme1.proxmox.proxmox
'''

EXAMPLES = r'''
- name: Create a replication job
  stevefulme1.proxmox.proxmox_replication:
    api_host: proxmox.example.com
    api_user: root@pam
    api_token_id: mytoken
    api_token_secret: xxxxxxxx-xxxx-xxxx-xxxx-xxxxxxxxxxxx
    rep_id: "100-0"
    target: pve2
    schedule: "*/15"
    rate: 10.0
    comment: "Replicate VM 100 to pve2"
    state: present

- name: Disable a replication job
  stevefulme1.proxmox.proxmox_replication:
    api_host: proxmox.example.com
    api_user: root@pam
    api_token_id: mytoken
    api_token_secret: xxxxxxxx-xxxx-xxxx-xxxx-xxxxxxxxxxxx
    rep_id: "100-0"
    target: pve2
    disable: true
    state: present

- name: Remove a replication job
  stevefulme1.proxmox.proxmox_replication:
    api_host: proxmox.example.com
    api_user: root@pam
    api_token_id: mytoken
    api_token_secret: xxxxxxxx-xxxx-xxxx-xxxx-xxxxxxxxxxxx
    rep_id: "100-0"
    target: pve2
    state: absent
'''

RETURN = r'''
rep_id:
  description: The replication job ID that was managed.
  type: str
  returned: always
  sample: "100-0"
msg:
  description: A human-readable result message.
  type: str
  returned: always
  sample: "Replication job '100-0' created successfully."
diff:
  description: The managed job settings before and after the run.
  type: dict
  returned: always
  sample:
    before: {"target": "core02", "schedule": "*/15", "rate": null, "comment": "", "disable": false}
    after: {"target": "core02", "schedule": "*/5", "rate": 50.0, "comment": "", "disable": false}
'''

from ansible_collections.stevefulme1.proxmox.plugins.module_utils import _cluster as cl
from ansible_collections.stevefulme1.proxmox.plugins.module_utils.proxmox import (
    ProxmoxModule,
)


DEFAULT_SCHEDULE = '*/15'


def _rate(value):
    if value is None or value == '':
        return None
    return float(value)


def job_state(job):
    """The settings the module manages, with Proxmox VE defaults for missing values."""
    if job is None:
        return {}
    return dict(
        target=job.get('target'),
        schedule=job.get('schedule') or DEFAULT_SCHEDULE,
        rate=_rate(job.get('rate')),
        comment=job.get('comment') or '',
        disable=cl.pve_bool(job.get('disable')),
    )


def _api_rate(rate):
    return int(rate) if rate == int(rate) else rate


def main():
    proxmox_module = ProxmoxModule(
        argument_spec=dict(
            rep_id=dict(type='str', required=True),
            target=dict(type='str', required=True),
            schedule=dict(type='str'),
            rate=dict(type='float'),
            comment=dict(type='str'),
            disable=dict(type='bool'),
            remove_job=dict(type='str', choices=['local', 'full']),
            state=dict(
                type='str', default='present',
                choices=['present', 'absent'],
            ),
        ),
        supports_check_mode=True,
    )

    module = proxmox_module.module
    params = module.params
    proxmox = proxmox_module.get_api()

    rep_id = params['rep_id']
    state = params['state']
    remove_job = params.get('remove_job')
    if params['rate'] is not None and params['rate'] != 0 and params['rate'] < 1:
        module.fail_json(msg='rate must be at least 1 (MB/s), or 0 to remove the limit')

    try:
        jobs = proxmox.cluster.replication.get()
    except Exception as e:
        module.fail_json(msg="Failed to list replication jobs: {0}".format(str(e)))

    existing = None
    for job in jobs or []:
        if job.get('id') == rep_id:
            existing = job
            break
    before = job_state(existing)

    changed = False

    if state == 'present':
        if existing is None:
            changed = True
            msg = "Replication job '{0}' created successfully.".format(rep_id)
            post = dict(id=rep_id, type='local', target=params['target'],
                        schedule=params['schedule'] or DEFAULT_SCHEDULE)
            if params['rate']:
                post['rate'] = _api_rate(params['rate'])
            if params['comment']:
                post['comment'] = params['comment']
            if params['disable'] is not None:
                post['disable'] = int(params['disable'])
            after = job_state(post)
            if not module.check_mode:
                try:
                    proxmox.cluster.replication.post(**post)
                except Exception as e:
                    module.fail_json(msg="Failed to create replication job '{0}': {1}".format(rep_id, str(e)))
        else:
            if params['target'] != before['target']:
                module.fail_json(
                    msg="Replication job '{0}' replicates to '{1}'; Proxmox VE can't change the target of a job "
                        "to '{2}'. Remove the job and create it again.".format(rep_id, before['target'],
                                                                               params['target']),
                    rep_id=rep_id, diff=dict(before=before, after=before))
            put = {}
            delete = []
            after = dict(before)
            if params['schedule'] is not None and params['schedule'] != before['schedule']:
                put['schedule'] = after['schedule'] = params['schedule']
            if params['rate'] is not None:
                wanted = params['rate'] or None
                if wanted != before['rate']:
                    after['rate'] = wanted
                    if wanted is None:
                        delete.append('rate')
                    else:
                        put['rate'] = _api_rate(wanted)
            if params['comment'] is not None and params['comment'] != before['comment']:
                after['comment'] = params['comment']
                if params['comment']:
                    put['comment'] = params['comment']
                else:
                    delete.append('comment')
            if params['disable'] is not None and params['disable'] != before['disable']:
                after['disable'] = params['disable']
                put['disable'] = int(params['disable'])

            if put or delete:
                changed = True
                msg = "Replication job '{0}' updated successfully.".format(rep_id)
                if not module.check_mode:
                    if delete:
                        put['delete'] = ','.join(delete)
                    if existing.get('digest'):
                        put['digest'] = existing['digest']
                    try:
                        proxmox.cluster.replication(rep_id).put(**put)
                    except Exception as e:
                        module.fail_json(msg="Failed to update replication job '{0}': {1}".format(rep_id, str(e)))
            else:
                msg = "Replication job '{0}' is already up to date.".format(rep_id)

    else:
        after = {}
        if existing is not None:
            changed = True
            msg = "Replication job '{0}' deleted successfully.".format(rep_id)
            if not module.check_mode:
                try:
                    delete_params = {}
                    if remove_job:
                        delete_params['keep'] = 1 if remove_job == 'local' else 0
                    proxmox.cluster.replication(rep_id).delete(**delete_params)
                except Exception as e:
                    module.fail_json(msg="Failed to delete replication job '{0}': {1}".format(rep_id, str(e)))
        else:
            msg = "Replication job '{0}' does not exist.".format(rep_id)

    module.exit_json(changed=changed, rep_id=rep_id, msg=msg, diff=dict(before=before, after=after))


if __name__ == '__main__':
    main()
