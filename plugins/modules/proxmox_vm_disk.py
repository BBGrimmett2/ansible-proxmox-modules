#!/usr/bin/python
# -*- coding: utf-8 -*-

# Copyright: (c) 2026, sfulmer
# GNU General Public License v3.0+ (see COPYING or https://www.gnu.org/licenses/gpl-3.0.txt)

from __future__ import absolute_import, division, print_function
__metaclass__ = type

DOCUMENTATION = r'''
---
module: proxmox_vm_disk
short_description: Manage individual VM disks in Proxmox VE
description:
  - Resize, move, or import disks for a virtual machine in Proxmox VE, or remove an unused disk.
  - C(resize) and C(import) are actions; they always report a change.
  - C(move) reads the VM config first. A disk already on O(storage) (in O(format), if given) reports
    no change, also in check mode. Otherwise it calls C(POST /nodes/{node}/qemu/{vmid}/move_disk),
    waits for the task until O(timeout) and fails with the task's exit status and log tail if it
    doesn't end OK. It then returns the old and new volume IDs and the C(unusedN) key the old volume got.
  - Proxmox VE refuses a move to the same storage in the same format, so the module never sends one.
  - C(efidisk0) and C(tpmstate0) can be moved like other disks. Proxmox VE decides whether a disk of a
    running VM can be moved; if it refuses, the module fails with its error. Stop the VM and retry.
  - C(remove_unused) removes one C(unusedN) entry from the VM config and so deletes its volume.
    O(disk) must be an C(unusedN) key; any other disk is refused. The module reads the config first.
    An absent key reports no change. If O(volume) is given and the key holds a different volume,
    the module fails and changes nothing. Otherwise it sends C(delete=<key>) with the config digest to
    C(PUT /nodes/{node}/qemu/{vmid}/config), waits for any task it returns, then re-reads the config
    and lists the volume's storage to check that the key and the volume are gone.
    Check mode reports whether the key would be removed and which volume it holds.
version_added: "1.0.0"
author:
  - Steve Fulmer (@stevefulme1)
options:
  node:
    description:
      - The Proxmox node the VM resides on.
    type: str
    required: true
  vmid:
    description:
      - The VM ID.
    type: int
    required: true
  disk:
    description:
      - The disk identifier (e.g. C(scsi0), C(virtio0), C(sata1), C(efidisk0), C(tpmstate0)).
      - For C(remove_unused), an C(unusedN) key such as C(unused0).
    type: str
    required: true
  action:
    description:
      - The disk operation to perform.
    type: str
    required: true
    choices:
      - resize
      - move
      - import
      - remove_unused
  size:
    description:
      - The new size or size increment for the C(resize) action.
      - Use C(+10G) to add 10 GiB or C(50G) for an absolute size.
    type: str
  storage:
    description:
      - Target storage for the C(move) action.
    type: str
  source:
    description:
      - Path to the disk image file for the C(import) action.
    type: str
  format:
    description:
      - Disk image format.
      - For C(move), the target format. Without it, Proxmox VE keeps the format where the target
        storage supports it.
    type: str
    choices:
      - raw
      - qcow2
      - vmdk
  delete:
    description:
      - Whether to delete the source volume after a successful C(move).
      - When false, Proxmox VE keeps the source volume and adds it to the VM config as C(unusedN);
        RV(unused_key) names it.
    type: bool
    default: false
  bwlimit:
    description:
      - Bandwidth limit for C(move), in KiB/s. Without it, the storage or datacenter limit applies.
    type: int
  volume:
    description:
      - For C(remove_unused), the volume ID O(disk) must hold, such as C(local:100/vm-100-disk-0.qcow2).
      - If the key holds a different volume, the module fails and removes nothing.
    type: str
  digest:
    description:
      - For C(move) and C(remove_unused), the VM config digest the change must match.
      - Without it, the module sends the digest of the config it read, so a config changed in
        between makes the change fail instead of acting on stale data.
    type: str
  timeout:
    description:
      - Seconds to wait for the C(move) task, or for a C(remove_unused) task if the API returns one.
    type: int
    default: 3600
extends_documentation_fragment:
  - stevefulme1.proxmox.proxmox
'''

EXAMPLES = r'''
- name: Resize a disk by 10G
  stevefulme1.proxmox.proxmox_vm_disk:
    api_host: proxmox.example.com
    api_user: root@pam
    api_token_id: mytoken
    api_token_secret: xxxxxxxx-xxxx-xxxx-xxxx-xxxxxxxxxxxx
    node: pve1
    vmid: 100
    disk: scsi0
    action: resize
    size: "+10G"

- name: Move a disk to different storage
  stevefulme1.proxmox.proxmox_vm_disk:
    api_host: proxmox.example.com
    api_user: root@pam
    api_token_id: mytoken
    api_token_secret: xxxxxxxx-xxxx-xxxx-xxxx-xxxxxxxxxxxx
    node: pve1
    vmid: 100
    disk: scsi0
    action: move
    storage: local-lvm
    delete: true

- name: Import a disk image
  stevefulme1.proxmox.proxmox_vm_disk:
    api_host: proxmox.example.com
    api_user: root@pam
    api_token_id: mytoken
    api_token_secret: xxxxxxxx-xxxx-xxxx-xxxx-xxxxxxxxxxxx
    node: pve1
    vmid: 100
    disk: scsi1
    action: import
    source: /var/lib/vz/images/focal-server-cloudimg-amd64.img
    storage: local-lvm
    format: raw

- name: Remove the source volume a move left behind
  stevefulme1.proxmox.proxmox_vm_disk:
    api_host: proxmox.example.com
    api_user: root@pam
    api_token_id: mytoken
    api_token_secret: xxxxxxxx-xxxx-xxxx-xxxx-xxxxxxxxxxxx
    node: pve1
    vmid: 100
    disk: unused0
    action: remove_unused
    volume: local:100/vm-100-disk-0.qcow2
'''

RETURN = r'''
vmid:
  description: The VM ID whose disk was managed.
  type: int
  returned: always
  sample: 100
disk:
  description: The disk identifier that was managed.
  type: str
  returned: always
  sample: scsi0
msg:
  description: A human-readable result message.
  type: str
  returned: always
  sample: "Disk 'scsi0' resized successfully on VM 100."
old_volume:
  description: For C(move), the volume ID of the disk before the run.
  type: str
  returned: action is move
  sample: local:100/vm-100-disk-0.qcow2
new_volume:
  description:
    - For C(move), the volume ID of the disk after the run.
    - Equal to RV(old_volume) when nothing was moved. In check mode, null when a move would happen.
  type: str
  returned: action is move
  sample: local-zfs:vm-100-disk-1
unused_key:
  description: For C(move), the config key (C(unusedN)) the old volume was given; null if it was deleted.
  type: str
  returned: action is move and the disk was moved
  sample: unused0
removed_volume:
  description:
    - For C(remove_unused), the volume ID the C(unusedN) key held, now removed.
    - In check mode, the volume that would be removed. Null when the key is absent.
  type: str
  returned: action is remove_unused
  sample: local:100/vm-100-disk-0.qcow2
upid:
  description:
    - For C(move), the move task.
    - For C(remove_unused), the task the config change returned, if any.
  type: str
  returned: action is move and the disk was moved, or action is remove_unused and the API returned a task
task:
  description: The final status of the task in RV(upid).
  type: dict
  returned: when RV(upid) is returned
diff:
  description: For C(move), the disk's volume before and after; for C(remove_unused), the key before and after.
  type: dict
  returned: action is move or remove_unused
'''

import re

from ansible_collections.stevefulme1.proxmox.plugins.module_utils import _cluster as cl
from ansible_collections.stevefulme1.proxmox.plugins.module_utils.proxmox import (
    ProxmoxModule,
)

FORMAT_SUFFIXES = ('raw', 'qcow2', 'vmdk')
UNUSED_KEY_RE = re.compile(r'^unused\d+$')


def _do_resize(proxmox, node, vmid, disk, size):
    """Resize a VM disk."""
    proxmox.nodes(node).qemu(vmid).resize.put(disk=disk, size=size)
    return "Disk '{0}' resized successfully on VM {1}.".format(disk, vmid)


def _do_import(proxmox, node, vmid, disk, source, storage, fmt):
    """Import an external disk image."""
    import_str = '{0}:0,import-from={1}'.format(storage, source)
    if fmt:
        import_str += ',format={0}'.format(fmt)
    data = {disk: import_str}
    proxmox.nodes(node).qemu(vmid).config.put(**data)
    return "Disk image imported to '{0}' on VM {1}.".format(disk, vmid)


def drive_volume(value):
    """The volume ID of a drive config value ('local:100/vm-100-disk-0.qcow2,size=32G')."""
    for part in str(value or '').split(','):
        part = part.strip()
        if part.startswith('file='):
            return part[len('file='):]
        if '=' not in part:
            return part
    return None


def volume_storage(volume):
    if volume and ':' in volume and not volume.startswith('/'):
        return volume.split(':', 1)[0]
    return None


def volume_format(volume):
    """The image format a volume name implies; raw for block storage volumes without a suffix."""
    match = re.search(r'\.([a-z0-9]+)$', volume or '')
    if match and match.group(1) in FORMAT_SUFFIXES:
        return match.group(1)
    return 'raw'


def get_config(module, proxmox, node, vmid):
    try:
        return proxmox.nodes(node).qemu(vmid).config.get() or {}
    except Exception as e:
        module.fail_json(msg='Failed to read the config of VM {0}: {1}'.format(vmid, e))


def _move(proxmox_module, proxmox, node, vmid, disk):
    module = proxmox_module.module
    params = module.params
    storage = params['storage']
    fmt = params['format']

    config = get_config(module, proxmox, node, vmid)
    if disk not in config:
        module.fail_json(msg="VM {0} has no disk '{1}'.".format(vmid, disk), vmid=vmid, disk=disk)
    old_volume = drive_volume(config[disk])
    old_storage = volume_storage(old_volume)
    if old_storage is None or 'media=cdrom' in str(config[disk]):
        module.fail_json(msg="Disk '{0}' of VM {1} is not a storage volume ({2}); it can't be moved.".format(
            disk, vmid, config[disk]), vmid=vmid, disk=disk)

    result = dict(vmid=vmid, disk=disk, old_volume=old_volume)
    if old_storage == storage and (fmt is None or fmt == volume_format(old_volume)):
        module.exit_json(changed=False, new_volume=old_volume,
                         msg="Disk '{0}' of VM {1} is already on storage '{2}'.".format(disk, vmid, storage),
                         diff=dict(before=dict(volume=old_volume), after=dict(volume=old_volume)), **result)

    if module.check_mode:
        module.exit_json(changed=True, new_volume=None,
                         msg="Disk '{0}' of VM {1} would be moved from '{2}' to '{3}'.".format(
                             disk, vmid, old_storage, storage),
                         diff=dict(before=dict(volume=old_volume), after=dict(storage=storage)), **result)

    data = {'disk': disk, 'storage': storage, 'delete': 1 if params['delete'] else 0}
    if fmt:
        data['format'] = fmt
    if params['bwlimit'] is not None:
        data['bwlimit'] = params['bwlimit']
    digest = params['digest'] or config.get('digest')
    if digest:
        data['digest'] = digest
    try:
        upid = proxmox.nodes(node).qemu(vmid).move_disk.post(**data)
    except Exception as e:
        module.fail_json(msg="Failed to move disk '{0}' of VM {1} to '{2}': {3}".format(disk, vmid, storage, e),
                         **result)
    task = cl.wait_for_task(proxmox_module, upid, params['timeout'], 'disk move', **result)

    after = get_config(module, proxmox, node, vmid)
    new_volume = drive_volume(after.get(disk))
    unused_key = None
    for key in sorted(after):
        if UNUSED_KEY_RE.match(key) and drive_volume(after[key]) == old_volume:
            unused_key = key
            break
    if volume_storage(new_volume) != storage:
        module.fail_json(
            msg="The move task {0} ended OK, but disk '{1}' of VM {2} is on '{3}', not '{4}'.".format(
                upid, disk, vmid, new_volume, storage),
            upid=upid, task=task, new_volume=new_volume, **result)
    module.exit_json(changed=True, new_volume=new_volume, unused_key=unused_key, upid=upid, task=task,
                     msg="Disk '{0}' of VM {1} moved to storage '{2}'.".format(disk, vmid, storage),
                     diff=dict(before=dict(volume=old_volume), after=dict(volume=new_volume)), **result)


def volume_listed(module, proxmox, node, vmid, volid, fail_extra):
    """Whether the volid still shows in its storage's content listing on the node."""
    storage = volume_storage(volid)
    try:
        contents = proxmox.nodes(node).storage(storage).content.get(vmid=vmid)
    except Exception as e:
        module.fail_json(msg="Failed to list storage '{0}' on node '{1}' to check that {2} is gone: {3}".format(
            storage, node, volid, e), **fail_extra)
    if not isinstance(contents, list):
        module.fail_json(msg="Unexpected content listing for storage '{0}': {1!r}".format(storage, contents),
                         **fail_extra)
    return any(isinstance(item, dict) and item.get('volid') == volid for item in contents)


def _remove_unused(proxmox_module, proxmox, node, vmid, disk):
    module = proxmox_module.module
    params = module.params
    result = dict(vmid=vmid, disk=disk)

    if not UNUSED_KEY_RE.match(disk):
        module.fail_json(msg="remove_unused only removes unusedN keys; '{0}' is not one.".format(disk), **result)

    config = get_config(module, proxmox, node, vmid)
    if disk not in config:
        module.exit_json(changed=False, removed_volume=None,
                         msg="VM {0} has no '{1}'; nothing to remove.".format(vmid, disk),
                         diff=dict(before=dict(), after=dict()), **result)

    volume = drive_volume(config[disk])
    if params['volume'] is not None and params['volume'] != volume:
        module.fail_json(msg="'{0}' of VM {1} holds '{2}', not '{3}'; nothing was removed.".format(
            disk, vmid, volume, params['volume']), volume=volume, **result)

    diff = dict(before={disk: volume}, after=dict())
    if module.check_mode:
        module.exit_json(changed=True, removed_volume=volume,
                         msg="'{0}' ({1}) of VM {2} would be removed.".format(disk, volume, vmid),
                         diff=diff, **result)

    data = {'delete': disk}
    digest = params['digest'] or config.get('digest')
    if digest:
        data['digest'] = digest
    try:
        upid = proxmox.nodes(node).qemu(vmid).config.put(**data)
    except Exception as e:
        module.fail_json(msg="Failed to remove '{0}' ({1}) of VM {2}: {3}".format(disk, volume, vmid, e),
                         volume=volume, **result)
    if isinstance(upid, str) and upid.startswith('UPID:'):
        result['task'] = cl.wait_for_task(proxmox_module, upid, params['timeout'], 'unused disk removal',
                                          volume=volume, **result)
        result['upid'] = upid

    after = get_config(module, proxmox, node, vmid)
    if disk in after:
        module.fail_json(msg="'{0}' is still in the config of VM {1} after the removal: {2}".format(
            disk, vmid, after[disk]), volume=volume, **result)
    if volume_storage(volume) and volume_listed(module, proxmox, node, vmid, volume, dict(result, volume=volume)):
        module.fail_json(
            msg="'{0}' was removed from VM {1}, but volume {2} still exists (a snapshot may still use it).".format(
                disk, vmid, volume), volume=volume, **result)
    module.exit_json(changed=True, removed_volume=volume,
                     msg="'{0}' ({1}) removed from VM {2}.".format(disk, volume, vmid), diff=diff, **result)


def main():
    proxmox_module = ProxmoxModule(
        argument_spec=dict(
            node=dict(type='str', required=True),
            vmid=dict(type='int', required=True),
            disk=dict(type='str', required=True),
            action=dict(
                type='str', required=True,
                choices=['resize', 'move', 'import', 'remove_unused'],
            ),
            size=dict(type='str'),
            storage=dict(type='str'),
            source=dict(type='str'),
            format=dict(type='str', choices=['raw', 'qcow2', 'vmdk']),
            delete=dict(type='bool', default=False),
            bwlimit=dict(type='int'),
            volume=dict(type='str'),
            digest=dict(type='str'),
            timeout=dict(type='int', default=3600),
        ),
        required_if=[
            ('action', 'resize', ['size']),
            ('action', 'move', ['storage']),
            ('action', 'import', ['source', 'storage']),
        ],
        supports_check_mode=True,
    )
    module = proxmox_module.module
    proxmox = proxmox_module.get_api()

    node = module.params['node']
    vmid = module.params['vmid']
    disk = module.params['disk']
    action = module.params['action']

    if action == 'move':
        _move(proxmox_module, proxmox, node, vmid, disk)
    if action == 'remove_unused':
        _remove_unused(proxmox_module, proxmox, node, vmid, disk)

    if module.check_mode:
        module.exit_json(
            changed=True, vmid=vmid, disk=disk,
            msg="Disk '{0}' {1} would be performed on VM {2}.".format(
                disk, action, vmid,
            ),
        )

    try:
        if action == 'resize':
            msg = _do_resize(proxmox, node, vmid, disk, module.params['size'])
        else:
            msg = _do_import(
                proxmox, node, vmid, disk,
                module.params['source'],
                module.params['storage'],
                module.params.get('format'),
            )
    except Exception as e:
        module.fail_json(msg="Failed to {0} disk '{1}' on VM {2}: {3}".format(action, disk, vmid, e))

    module.exit_json(changed=True, vmid=vmid, disk=disk, msg=msg)


if __name__ == '__main__':
    main()
