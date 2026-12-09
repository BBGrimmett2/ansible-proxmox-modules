# -*- coding: utf-8 -*-
# Copyright: (c) 2026, sfulmer
# GNU General Public License v3.0+ (see COPYING or https://www.gnu.org/licenses/gpl-3.0.txt)

from __future__ import absolute_import, division, print_function
__metaclass__ = type

"""Tests for proxmox_node_disk_wipe (H-017).

Disk list entries follow PVE 9 GET /nodes/{node}/disks/list?include-partitions=1.
"""

from tests.unit.plugins.modules.stage4_fixtures import clock, pve, run, task  # noqa: F401  pylint: disable=unused-import

UPID = 'UPID:core02:00001F40:0012D687:6757A1B2:wipedisk:/dev/nvme0n1:root@pam:'
SERIAL = 'S7DNNJ0X123456'
BY_ID = '/dev/disk/by-id/nvme-Samsung_SSD_990_PRO_2TB_' + SERIAL

ROOT_DISK = {'devpath': '/dev/sda', 'type': 'ssd', 'serial': 'BTWA1234', 'used': 'partitions', 'gpt': 1,
             'mounted': 0, 'osdid': -1, 'osdid-list': None, 'health': 'PASSED', 'size': 240057409536,
             'by_id_link': '/dev/disk/by-id/ata-INTEL_SSDSC2KB240G8_BTWA1234', 'wwn': '0x55cd2e415a1b2c3d'}
ROOT_PARTS = [
    {'devpath': '/dev/sda1', 'parent': '/dev/sda', 'type': 'partition', 'used': 'BIOS boot', 'gpt': 1,
     'mounted': 0, 'size': 1031168, 'osdid': -1},
    {'devpath': '/dev/sda2', 'parent': '/dev/sda', 'type': 'partition', 'used': 'EFI', 'gpt': 1,
     'mounted': 1, 'size': 1073741824, 'osdid': -1},
    {'devpath': '/dev/sda3', 'parent': '/dev/sda', 'type': 'partition', 'used': 'LVM', 'gpt': 1,
     'mounted': 0, 'size': 238982578176, 'osdid': -1},
]
NVME = {'devpath': '/dev/nvme0n1', 'type': 'nvme', 'serial': SERIAL, 'used': 'partitions', 'gpt': 1,
        'mounted': 0, 'osdid': -1, 'osdid-list': None, 'health': 'PASSED', 'size': 2000398934016,
        'model': 'Samsung SSD 990 PRO 2TB', 'by_id_link': BY_ID, 'wwn': 'eui.0025384b31a2b3c4'}
NVME_PART = {'devpath': '/dev/nvme0n1p1', 'parent': '/dev/nvme0n1', 'type': 'partition', 'used': 'ext4',
             'gpt': 1, 'mounted': 0, 'size': 2000397795328, 'osdid': -1}
LVM = {'leaf': 0, 'children': [{'name': 'pve', 'size': 238982578176, 'free': 16106127360, 'leaf': 0,
                                'children': [{'name': '/dev/sda3', 'size': 238982578176, 'free': 16106127360,
                                              'leaf': 1}]}]}

PARAMS = dict(node='core02', disk='/dev/nvme0n1', serial=SERIAL, expected_usage=['partitions', 'ext4'])


def _disks(pve, entries):
    pve.nodes.return_value.disks.list.get.return_value = entries
    pve.nodes.return_value.disks.lvm.get.return_value = LVM
    pve.nodes.return_value.disks.zfs.get.return_value = []
    pve.nodes.return_value.disks.wipedisk.put.return_value = UPID
    pve.task_status.return_value = task(UPID)


def _wipe(pve):
    return pve.nodes.return_value.disks.wipedisk.put


def test_wipes_expected_usage_and_waits(pve, run):
    _disks(pve, [ROOT_DISK] + ROOT_PARTS + [NVME, NVME_PART])
    pve.task_status.side_effect = [task(UPID, status='running'), task(UPID)]
    result = run('proxmox_node_disk_wipe', PARAMS)
    assert result['changed']
    pve.nodes.return_value.disks.list.get.assert_called_once_with(**{'include-partitions': 1})
    _wipe(pve).assert_called_once_with(disk='/dev/nvme0n1')
    assert result['upid'] == UPID
    assert result['usage'] == ['partitions', 'ext4']
    assert result['task']['exitstatus'] == 'OK'
    assert pve.task_status.call_count == 2


def test_by_id_path_is_resolved(pve, run):
    _disks(pve, [ROOT_DISK] + ROOT_PARTS + [NVME, NVME_PART])
    result = run('proxmox_node_disk_wipe', dict(PARAMS, disk=BY_ID))
    assert result['disk'] == '/dev/nvme0n1'
    _wipe(pve).assert_called_once_with(disk='/dev/nvme0n1')


def test_unknown_by_id_path_fails(pve, run):
    _disks(pve, [NVME, NVME_PART])
    result = run('proxmox_node_disk_wipe', dict(PARAMS, disk='/dev/disk/by-id/nvme-other'))
    assert result['failed']
    _wipe(pve).assert_not_called()


def test_serial_mismatch_refuses(pve, run):
    _disks(pve, [NVME, NVME_PART])
    result = run('proxmox_node_disk_wipe', dict(PARAMS, serial='S7DNNJ0X999999'))
    assert result['failed']
    assert 'Serial number mismatch' in result['msg']
    _wipe(pve).assert_not_called()


def test_mounted_disk_refuses_even_when_named(pve, run):
    _disks(pve, [NVME, dict(NVME_PART, mounted=1)])
    result = run('proxmox_node_disk_wipe', dict(PARAMS, expected_usage=['partitions', 'ext4', 'mounted']))
    assert result['failed']
    assert 'mounted' in result['msg']
    _wipe(pve).assert_not_called()


def test_root_disk_refuses(pve, run):
    _disks(pve, [dict(ROOT_DISK)] + [dict(p, mounted=0) for p in ROOT_PARTS])
    result = run('proxmox_node_disk_wipe', dict(node='core02', disk='/dev/sda', serial='BTWA1234',
                                                expected_usage=['partitions', 'BIOS boot', 'EFI', 'LVM']))
    assert result['failed']
    assert 'root filesystem' in result['msg']
    _wipe(pve).assert_not_called()


def test_root_pool_member_refuses(pve, run):
    _disks(pve, [NVME, dict(NVME_PART, used='ZFS')])
    pve.nodes.return_value.disks.zfs.get.return_value = [{'name': 'rpool', 'health': 'ONLINE'}]
    pve.nodes.return_value.disks.zfs.return_value.get.return_value = {
        'name': 'rpool', 'state': 'ONLINE',
        'children': [{'name': 'nvme-Samsung_SSD_990_PRO_2TB_' + SERIAL + '-part3', 'state': 'ONLINE',
                      'read': 0, 'write': 0, 'cksum': 0, 'leaf': 1}]}
    result = run('proxmox_node_disk_wipe', dict(PARAMS, expected_usage=['partitions', 'zfs']))
    assert result['failed']
    assert 'root filesystem' in result['msg']


def test_unexpected_usage_refuses(pve, run):
    _disks(pve, [NVME, dict(NVME_PART, used='LVM')])
    result = run('proxmox_node_disk_wipe', PARAMS)
    assert result['failed']
    assert 'lvm' in result['msg']
    _wipe(pve).assert_not_called()


def test_ceph_osd_needs_naming(pve, run):
    _disks(pve, [dict(NVME, used='LVM', osdid=3)])
    result = run('proxmox_node_disk_wipe', dict(PARAMS, expected_usage=['LVM']))
    assert result['failed']
    assert 'ceph osd' in result['msg']


def test_unused_disk_is_no_change(pve, run):
    _disks(pve, [dict(NVME, used=None, gpt=0)])
    result = run('proxmox_node_disk_wipe', PARAMS)
    assert not result['changed']
    _wipe(pve).assert_not_called()


def test_check_mode_does_not_write(pve, run):
    _disks(pve, [NVME, NVME_PART])
    result = run('proxmox_node_disk_wipe', PARAMS, check_mode=True)
    assert result['changed']
    assert result['usage'] == ['partitions', 'ext4']
    _wipe(pve).assert_not_called()


def test_failed_task_fails_with_log(pve, run):
    _disks(pve, [NVME, NVME_PART])
    pve.task_status.return_value = task(UPID, exitstatus="disk/partition '/dev/nvme0n1p1' has a holder")
    pve.task_log.return_value = [{'n': 1, 't': "disk/partition '/dev/nvme0n1p1' has a holder"},
                                 {'n': 2, 't': 'TASK ERROR: wipe failed'}]
    result = run('proxmox_node_disk_wipe', PARAMS)
    assert result['failed']
    assert 'has a holder' in result['msg']
    assert result['log'][-1] == 'TASK ERROR: wipe failed'


def test_task_timeout_fails(pve, run):
    _disks(pve, [NVME, NVME_PART])
    pve.task_status.return_value = task(UPID, status='running')
    result = run('proxmox_node_disk_wipe', dict(PARAMS, timeout=10))
    assert result['failed']
    assert 'Timed out' in result['msg']


def test_partition_refused(pve, run):
    _disks(pve, [NVME, NVME_PART])
    result = run('proxmox_node_disk_wipe', dict(PARAMS, disk='/dev/nvme0n1p1'))
    assert result['failed']
    assert 'partition' in result['msg']


def test_wildcard_refused(pve, run):
    result = run('proxmox_node_disk_wipe', dict(PARAMS, disk='/dev/nvme*'))
    assert result['failed']
    pve.nodes.return_value.disks.list.get.assert_not_called()
