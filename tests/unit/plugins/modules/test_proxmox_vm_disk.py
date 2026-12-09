# -*- coding: utf-8 -*-
# Copyright: (c) 2026, sfulmer
# GNU General Public License v3.0+ (see COPYING or https://www.gnu.org/licenses/gpl-3.0.txt)

from __future__ import absolute_import, division, print_function
__metaclass__ = type

"""Tests for proxmox_vm_disk action=move (H-018).

VM configs follow PVE 9 GET /nodes/{node}/qemu/{vmid}/config.
"""

from tests.unit.plugins.modules.stage4_fixtures import clock, pve, run, task  # noqa: F401  pylint: disable=unused-import

UPID = 'UPID:core01:00003A2B:0015C3D4:6757B2C3:qmmove:100:root@pam:'
DIGEST = '0d1c2b3a4f5e6d7c8b9a0f1e2d3c4b5a69788796'
BEFORE = {'digest': DIGEST, 'name': 'web01', 'memory': '4096', 'boot': 'order=scsi0',
          'scsi0': 'local:100/vm-100-disk-0.qcow2,iothread=1,size=32G',
          'efidisk0': 'local:100/vm-100-disk-1.qcow2,efitype=4m,pre-enrolled-keys=1,size=528K',
          'tpmstate0': 'local:100/vm-100-disk-2.raw,size=4M,version=v2.0',
          'ide2': 'none,media=cdrom'}
AFTER = dict(BEFORE, digest='aa1c2b3a4f5e6d7c8b9a0f1e2d3c4b5a69788796',
             scsi0='local-zfs:vm-100-disk-3,iothread=1,size=32G',
             unused0='local:100/vm-100-disk-0.qcow2')
MOVE = dict(node='core01', vmid=100, disk='scsi0', action='move', storage='local-zfs')


def _qemu(pve):
    return pve.nodes.return_value.qemu.return_value


def _configs(pve, *configs):
    _qemu(pve).config.get.side_effect = [dict(c) for c in configs]
    _qemu(pve).move_disk.post.return_value = UPID
    pve.task_status.return_value = task(UPID)


def test_already_on_target_is_no_change(pve, run):
    _configs(pve, AFTER)
    result = run('proxmox_vm_disk', MOVE)
    assert not result['changed']
    assert result['old_volume'] == result['new_volume'] == 'local-zfs:vm-100-disk-3'
    _qemu(pve).move_disk.post.assert_not_called()


def test_same_storage_other_format_moves(pve, run):
    _configs(pve, BEFORE, dict(BEFORE, scsi0='local:100/vm-100-disk-3.raw,size=32G'))
    result = run('proxmox_vm_disk', dict(MOVE, storage='local', format='raw'))
    assert result['changed']
    assert result['new_volume'] == 'local:100/vm-100-disk-3.raw'


def test_move_waits_and_returns_volumes(pve, run):
    _configs(pve, BEFORE, AFTER)
    pve.task_status.side_effect = [task(UPID, status='running'), task(UPID, status='running'), task(UPID)]
    result = run('proxmox_vm_disk', dict(MOVE, bwlimit=102400, format='raw'))
    assert result['changed']
    _qemu(pve).move_disk.post.assert_called_once_with(disk='scsi0', storage='local-zfs', delete=0,
                                                      format='raw', bwlimit=102400, digest=DIGEST)
    assert pve.task_status.call_count == 3
    assert result['old_volume'] == 'local:100/vm-100-disk-0.qcow2'
    assert result['new_volume'] == 'local-zfs:vm-100-disk-3'
    assert result['unused_key'] == 'unused0'
    assert result['upid'] == UPID
    assert result['diff'] == {'before': {'volume': 'local:100/vm-100-disk-0.qcow2'},
                              'after': {'volume': 'local-zfs:vm-100-disk-3'}}


def test_caller_digest_wins(pve, run):
    _configs(pve, BEFORE, AFTER)
    run('proxmox_vm_disk', dict(MOVE, digest='feedface'))
    assert _qemu(pve).move_disk.post.call_args[1]['digest'] == 'feedface'


def test_delete_true_has_no_unused_key(pve, run):
    after = dict(AFTER)
    del after['unused0']
    _configs(pve, BEFORE, after)
    result = run('proxmox_vm_disk', dict(MOVE, delete=True))
    assert _qemu(pve).move_disk.post.call_args[1]['delete'] == 1
    assert result['unused_key'] is None


def test_failed_task_fails(pve, run):
    _configs(pve, BEFORE)
    pve.task_status.return_value = task(UPID, exitstatus="storage migration failed: zfs error: out of space")
    pve.task_log.return_value = [{'n': 1, 't': 'drive mirror is starting for drive-scsi0'},
                                 {'n': 2, 't': 'TASK ERROR: storage migration failed: zfs error: out of space'}]
    result = run('proxmox_vm_disk', MOVE)
    assert result['failed']
    assert 'out of space' in result['msg']
    assert result['log'][-1].startswith('TASK ERROR')
    assert result['old_volume'] == 'local:100/vm-100-disk-0.qcow2'


def test_check_mode_reports_move_without_posting(pve, run):
    _configs(pve, BEFORE)
    result = run('proxmox_vm_disk', MOVE, check_mode=True)
    assert result['changed']
    _qemu(pve).move_disk.post.assert_not_called()


def test_check_mode_no_change_when_on_target(pve, run):
    _configs(pve, AFTER)
    result = run('proxmox_vm_disk', MOVE, check_mode=True)
    assert not result['changed']


def test_efidisk_and_tpmstate(pve, run):
    for disk, old in (('efidisk0', 'local:100/vm-100-disk-1.qcow2'), ('tpmstate0', 'local:100/vm-100-disk-2.raw')):
        new = 'local-zfs:vm-100-disk-9'
        _configs(pve, BEFORE, dict(BEFORE, **{disk: new + ',size=4M', 'unused1': old}))
        result = run('proxmox_vm_disk', dict(MOVE, disk=disk))
        assert result['changed']
        assert result['new_volume'] == new
        assert result['unused_key'] == 'unused1'


def test_missing_disk_fails(pve, run):
    _configs(pve, BEFORE)
    result = run('proxmox_vm_disk', dict(MOVE, disk='scsi5'))
    assert result['failed']
    _qemu(pve).move_disk.post.assert_not_called()


def test_cdrom_fails(pve, run):
    _configs(pve, BEFORE)
    result = run('proxmox_vm_disk', dict(MOVE, disk='ide2'))
    assert result['failed']


def test_resize_still_works(pve, run):
    result = run('proxmox_vm_disk', dict(node='core01', vmid=100, disk='scsi0', action='resize', size='+10G'))
    assert result['changed']
    _qemu(pve).resize.put.assert_called_once_with(disk='scsi0', size='+10G')
