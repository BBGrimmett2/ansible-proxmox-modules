#!/usr/bin/python
# -*- coding: utf-8 -*-

# Copyright: (c) 2026, sfulmer
# GNU General Public License v3.0+ (see COPYING or https://www.gnu.org/licenses/gpl-3.0.txt)

from __future__ import absolute_import, division, print_function
__metaclass__ = type

DOCUMENTATION = r'''
---
module: proxmox_node_disk_wipe
short_description: Wipe one disk on a Proxmox VE node
version_added: "0.3.0"
description:
  - Wipes one whole disk with C(PUT /nodes/{node}/disks/wipedisk) and waits for the task.
    Proxmox VE removes the filesystem, RAID and partition table signatures (C(wipefs --all) on the
    disk and its partitions) and zeroes the first 200 MiB.
  - Before anything is wiped, the module reads C(GET /nodes/{node}/disks/list?include-partitions=1)
    and checks the disk. It refuses, without wiping, in three cases.
  - First, when O(serial) doesn't match the serial number the API reports for the disk, so a
    renumbered device can't be wiped by mistake.
  - Second, when the disk or one of its partitions is mounted, or the disk holds the root filesystem
    (a physical volume of the C(pve) LVM volume group or a device of the C(rpool) ZFS pool).
    These refusals can't be overridden.
  - Third, when the disk or one of its partitions is in use (for example C(partitions), C(LVM), C(ZFS),
    C(ceph osd), C(Device Mapper) or a filesystem type such as C(ext4)) and O(expected_usage)
    doesn't name every usage found.
  - One disk per call. There are no wildcards and no lists.
  - A disk the API reports as unused, with no partitions and no GPT, reports C(changed=false).
  - In check mode the module reports whether the disk would be wiped, and its current usage.
author:
  - Steve Fulmer (@stevefulme1)
options:
  node:
    description: The node the disk is attached to.
    type: str
    required: true
  disk:
    description:
      - The whole disk to wipe, as a device path (C(/dev/nvme0n1), C(/dev/sdb)) or a
        C(/dev/disk/by-id/) path.
      - A by-id path must be the link the API reports for the disk (C(by_id_link)) or its
        C(wwn-) link; it is resolved to the device path through the API.
      - Partitions are refused.
    type: str
    required: true
  serial:
    description:
      - The serial number of the disk, exactly as C(serial) in
        M(stevefulme1.proxmox.proxmox_node_disks_info).
    type: str
    required: true
  expected_usage:
    description:
      - The usages the caller expects on the disk and its partitions, for example
        C([partitions, ext4]) for a disk with one ext4 partition.
      - Each usage the API reports (the C(used) value of the disk and of each partition, and
        C(ceph osd) for a Ceph OSD) must be named here, case-insensitively, or nothing is wiped.
      - Mounted disks and disks holding the root filesystem are refused whatever this says.
    type: list
    elements: str
    default: []
  timeout:
    description: Seconds to wait for the wipe task.
    type: int
    default: 300
extends_documentation_fragment:
  - stevefulme1.proxmox.proxmox
'''

EXAMPLES = r'''
- name: Wipe core02's NVMe, which holds one ext4 partition
  stevefulme1.proxmox.proxmox_node_disk_wipe:
    api_host: core02.example.com
    api_user: root@pam
    api_password: secret
    node: core02
    disk: /dev/disk/by-id/nvme-Samsung_SSD_990_PRO_2TB_S7DNNJ0X123456
    serial: S7DNNJ0X123456
    expected_usage:
      - partitions
      - ext4
'''

RETURN = r'''
disk:
  description: The device path of the disk.
  returned: always
  type: str
  sample: /dev/nvme0n1
serial:
  description: The serial number the API reports.
  returned: when the disk was found
  type: str
usage:
  description: Usages found on the disk and its partitions before the wipe, lower case.
  returned: when the disk was found
  type: list
  elements: str
  sample: ["partitions", "ext4"]
partitions:
  description: Partitions of the disk before the wipe, as the API lists them.
  returned: when the disk was found
  type: list
  elements: dict
upid:
  description: The wipe task.
  returned: when the disk was wiped
  type: str
task:
  description: The final status of the wipe task.
  returned: when the disk was wiped
  type: dict
diff:
  description: The disk's usage before and after.
  returned: when the disk was found
  type: dict
'''

import os

from ansible_collections.stevefulme1.proxmox.plugins.module_utils import _cluster as cl
from ansible_collections.stevefulme1.proxmox.plugins.module_utils.proxmox import ProxmoxModule

BY_ID = '/dev/disk/by-id/'
ROOT_VG = 'pve'
ROOT_POOL = 'rpool'
UNUSED = ('', 'unused')


def _used(entry):
    value = entry.get('used')
    if value is None or str(value).strip().lower() in UNUSED:
        return None
    return str(value).strip()


def _osd(entry):
    osdid = entry.get('osdid')
    try:
        return osdid is not None and int(osdid) >= 0
    except (TypeError, ValueError):
        return False


def find_disk(module, disks, wanted):
    """The disk entry for a device or by-id path; fails the module if there is none."""
    whole = [d for d in disks if d.get('type') != 'partition']
    if wanted.startswith(BY_ID):
        for entry in whole:
            links = [entry.get('by_id_link')]
            if entry.get('wwn'):
                links.append(BY_ID + 'wwn-' + str(entry['wwn']))
            if wanted in links:
                return entry
        module.fail_json(
            msg="No disk on the node has the by-id link '{0}'. Use the disk's by_id_link or device path "
                "from proxmox_node_disks_info.".format(wanted),
            disks=[dict(devpath=d.get('devpath'), by_id_link=d.get('by_id_link'), serial=d.get('serial')) for d in whole])
    for entry in disks:
        if entry.get('devpath') == wanted:
            if entry.get('type') == 'partition':
                module.fail_json(msg="'{0}' is a partition of {1}; only whole disks can be wiped.".format(
                    wanted, entry.get('parent')))
            return entry
    module.fail_json(msg="Disk '{0}' was not found on the node.".format(wanted),
                     disks=[dict(devpath=d.get('devpath'), serial=d.get('serial')) for d in whole])


def root_devices(module, api, node):
    """Device names (paths or vdev names) that hold the root filesystem."""
    names = []
    try:
        lvm = api.nodes(node).disks.lvm.get() or {}
    except Exception as e:
        module.fail_json(msg='Failed to read the LVM volume groups of {0}: {1}'.format(node, e))
    for vg in lvm.get('children') or []:
        if vg.get('name') == ROOT_VG:
            names.extend(pv.get('name') for pv in vg.get('children') or [] if pv.get('name'))
    try:
        pools = api.nodes(node).disks.zfs.get() or []
    except Exception as e:
        module.fail_json(msg='Failed to list the ZFS pools of {0}: {1}'.format(node, e))
    if any(p.get('name') == ROOT_POOL for p in pools):
        try:
            detail = api.nodes(node).disks.zfs(ROOT_POOL).get() or {}
        except Exception as e:
            module.fail_json(msg='Failed to read ZFS pool {0} on {1}: {2}'.format(ROOT_POOL, node, e))
        stack = list(detail.get('children') or [])
        while stack:
            vdev = stack.pop()
            if vdev.get('children'):
                stack.extend(vdev['children'])
            elif vdev.get('name'):
                names.append(vdev['name'])
    return names


def _holds(device_names, entry, partitions):
    """True if one of device_names is the disk, one of its partitions or a by-id link of either."""
    paths = [entry.get('devpath')] + [p.get('devpath') for p in partitions]
    bases = set(os.path.basename(p) for p in paths if p)
    link = os.path.basename(entry.get('by_id_link') or '')
    for name in device_names:
        base = os.path.basename(name)
        if base in bases:
            return True
        if link and (base == link or base.startswith(link + '-part')):
            return True
    return False


def main():
    proxmox_module = ProxmoxModule(
        argument_spec=dict(
            node=dict(type='str', required=True),
            disk=dict(type='str', required=True),
            serial=dict(type='str', required=True),
            expected_usage=dict(type='list', elements='str', default=[]),
            timeout=dict(type='int', default=300),
        ),
        supports_check_mode=True,
    )
    module = proxmox_module.module
    params = module.params
    node = params['node']
    wanted = params['disk'].strip()
    if not wanted.startswith('/dev/') or any(c in wanted for c in '*?[]'):
        module.fail_json(msg="disk must be one device path under /dev/ (no wildcards), got '{0}'".format(wanted))

    api = proxmox_module.get_api()
    try:
        disks = api.nodes(node).disks.list.get(**{'include-partitions': 1}) or []
    except Exception as e:
        module.fail_json(msg='Failed to list the disks of {0}: {1}'.format(node, e))

    entry = find_disk(module, disks, wanted)
    devpath = entry['devpath']
    serial = str(entry.get('serial') or '').strip()
    if serial != params['serial'].strip():
        module.fail_json(
            msg="Serial number mismatch for {0}: the API reports '{1}', expected '{2}'. Nothing was wiped.".format(
                devpath, serial, params['serial']),
            disk=devpath, serial=serial)

    partitions = [d for d in disks if d.get('type') == 'partition' and d.get('parent') == devpath]
    usage = []
    for item in [entry] + partitions:
        used = _used(item)
        if used and used.lower() not in usage:
            usage.append(used.lower())
        if _osd(item) and 'ceph osd' not in usage:
            usage.append('ceph osd')
    result = dict(disk=devpath, serial=serial, usage=usage, partitions=partitions)

    mounted = [item.get('devpath') for item in [entry] + partitions if cl.pve_bool(item.get('mounted'))]
    if mounted or 'mounted' in usage:
        module.fail_json(msg='Refusing to wipe {0}: mounted ({1}).'.format(devpath, ', '.join(mounted) or devpath),
                         **result)
    if _holds(root_devices(module, api, node), entry, partitions):
        module.fail_json(msg='Refusing to wipe {0}: it holds the root filesystem (LVM volume group {1} or ZFS '
                             'pool {2}).'.format(devpath, ROOT_VG, ROOT_POOL), **result)

    if not usage and not partitions and not cl.pve_bool(entry.get('gpt')):
        module.exit_json(changed=False, msg='{0} is already unused.'.format(devpath),
                         diff=dict(before=dict(usage=[]), after=dict(usage=[])), **result)

    expected = set(u.strip().lower() for u in params['expected_usage'] if u and u.strip())
    unexpected = [u for u in usage if u not in expected]
    if unexpected:
        module.fail_json(
            msg='Refusing to wipe {0}: it is in use ({1}). Name every usage in expected_usage to wipe it '
                'anyway.'.format(devpath, ', '.join(unexpected)),
            **result)

    diff = dict(before=dict(usage=usage, partitions=[p.get('devpath') for p in partitions]),
                after=dict(usage=[], partitions=[]))
    if module.check_mode:
        module.exit_json(changed=True, msg='{0} would be wiped.'.format(devpath), diff=diff, **result)

    try:
        upid = api.nodes(node).disks.wipedisk.put(disk=devpath)
    except Exception as e:
        module.fail_json(msg='Failed to wipe {0}: {1}'.format(devpath, e), **result)
    task = cl.wait_for_task(proxmox_module, upid, params['timeout'], 'disk wipe', **result)
    module.exit_json(changed=True, msg='{0} was wiped.'.format(devpath), upid=upid, task=task, diff=diff, **result)


if __name__ == '__main__':
    main()
