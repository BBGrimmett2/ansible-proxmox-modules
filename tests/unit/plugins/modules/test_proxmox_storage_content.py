# -*- coding: utf-8 -*-
# Copyright: (c) 2026, sfulmer
# GNU General Public License v3.0+ (see COPYING or https://www.gnu.org/licenses/gpl-3.0.txt)

from __future__ import absolute_import, division, print_function
__metaclass__ = type

"""Tests for proxmox_storage_content (H-025).

Content entries follow PVE 9 GET /nodes/{node}/storage/{storage}/content.
"""

from tests.unit.plugins.modules.stage4_fixtures import clock, pve, run, task  # noqa: F401  pylint: disable=unused-import

GIB = 1024 ** 3
VOLID = 'local-zfs:vm-9900-disk-0'
UPID = 'UPID:core01:00002A10:0013E2F1:6757B3C4:imgdel:local-zfs%3Avm-9900-disk-0:root@pam:'

VOL = {'volid': VOLID, 'content': 'images', 'format': 'raw', 'size': GIB, 'vmid': 9900, 'ctime': 1765300000}
# A guest disk whose volid contains 'vm-9900-disk-0' as a substring.
OTHER = {'volid': 'local-zfs:vm-9900-disk-0-old', 'content': 'images', 'format': 'raw', 'size': GIB,
         'vmid': 9900, 'ctime': 1765200000}
GUEST = {'volid': 'local-zfs:vm-19900-disk-0', 'content': 'images', 'format': 'raw', 'size': 32 * GIB,
         'vmid': 19900, 'ctime': 1765100000}

ALLOC = dict(node='core01', storage='local-zfs', content_type='images', vmid=9900, filename='vm-9900-disk-0',
             size='1G', state='present')
DELETE = dict(node='core01', storage='local-zfs', volid=VOLID, state='absent')


def _store(pve):
    return pve.nodes.return_value.storage.return_value


def _list(pve):
    return _store(pve).content.get


def _post(pve):
    return _store(pve).content.post


def _delete(pve):
    return _store(pve).content.return_value.delete


def _guests(pve, guests=(), configs=None):
    pve.cluster.resources.get.return_value = list(guests)
    pve.nodes.return_value.qemu.return_value.config.get.side_effect = (
        lambda: (configs or {}).get('qemu', {}))
    pve.nodes.return_value.lxc.return_value.config.get.side_effect = (
        lambda: (configs or {}).get('lxc', {}))


# Allocation

def test_allocate_creates_volume(pve, run):
    _list(pve).side_effect = [[GUEST], [GUEST, VOL]]
    _post(pve).return_value = VOLID
    result = run('proxmox_storage_content', ALLOC)
    assert result['changed']
    assert result['volid'] == VOLID
    _list(pve).assert_called_with(content='images')
    _post(pve).assert_called_once_with(vmid=9900, filename='vm-9900-disk-0', size=str(GIB // 1024), format='raw')
    assert result['content']['size'] == GIB


def test_repeat_allocate_reports_no_change(pve, run):
    _list(pve).return_value = [GUEST, VOL]
    result = run('proxmox_storage_content', ALLOC)
    assert not result['changed']
    assert result['volid'] == VOLID
    _post(pve).assert_not_called()


def test_allocate_size_mismatch_fails(pve, run):
    _list(pve).return_value = [VOL]
    result = run('proxmox_storage_content', dict(ALLOC, size='2G'))
    assert result['failed']
    assert 'size' in result['msg']
    _post(pve).assert_not_called()


def test_allocate_format_mismatch_fails(pve, run):
    _list(pve).return_value = [VOL]
    result = run('proxmox_storage_content', dict(ALLOC, format='qcow2'))
    assert result['failed']
    _post(pve).assert_not_called()


def test_allocate_finds_file_storage_volid(pve, run):
    vol = dict(VOL, volid='local:9900/vm-9900-disk-0.raw')
    _list(pve).return_value = [vol]
    result = run('proxmox_storage_content', dict(ALLOC, storage='local', filename='vm-9900-disk-0.raw'))
    assert not result['changed']
    assert result['volid'] == 'local:9900/vm-9900-disk-0.raw'


def test_allocate_refuses_other_content_types(pve, run):
    result = run('proxmox_storage_content', dict(ALLOC, content_type='iso'))
    assert result['failed']
    _list(pve).assert_not_called()
    _post(pve).assert_not_called()


def test_allocate_needs_vmid(pve, run):
    params = dict(ALLOC)
    del params['vmid']
    result = run('proxmox_storage_content', params)
    assert result['failed']
    _post(pve).assert_not_called()


def test_allocate_rejects_bad_size(pve, run):
    result = run('proxmox_storage_content', dict(ALLOC, size='1.5G'))
    assert result['failed']
    _post(pve).assert_not_called()


def test_allocate_substring_does_not_match(pve, run):
    _list(pve).side_effect = [[OTHER, GUEST], [OTHER, GUEST, VOL]]
    _post(pve).return_value = VOLID
    result = run('proxmox_storage_content', ALLOC)
    assert result['changed']
    _post(pve).assert_called_once()


def test_allocate_check_mode_does_not_write(pve, run):
    _list(pve).return_value = [GUEST]
    pve.storage.return_value.get.return_value = {'storage': 'local-zfs', 'type': 'zfspool'}
    result = run('proxmox_storage_content', ALLOC, check_mode=True)
    assert result['changed']
    assert result['volid'] == VOLID
    _post(pve).assert_not_called()


def test_allocate_check_mode_file_storage_volid(pve, run):
    _list(pve).return_value = []
    pve.storage.return_value.get.return_value = {'storage': 'local', 'type': 'dir'}
    result = run('proxmox_storage_content', dict(ALLOC, storage='local', filename='vm-9900-disk-0.raw'),
                 check_mode=True)
    assert result['volid'] == 'local:9900/vm-9900-disk-0.raw'
    _post(pve).assert_not_called()


# Listing errors

def test_listing_error_fails_absent(pve, run):
    _list(pve).side_effect = Exception('500 Internal Server Error: storage is not online')
    result = run('proxmox_storage_content', DELETE)
    assert result['failed']
    assert 'not online' in result['msg']
    _delete(pve).assert_not_called()


def test_listing_error_fails_allocate(pve, run):
    _list(pve).side_effect = Exception('500 Internal Server Error')
    result = run('proxmox_storage_content', ALLOC)
    assert result['failed']
    _post(pve).assert_not_called()


# Exact matching

def test_substring_filename_does_not_delete_other_volume(pve, run):
    _list(pve).return_value = [OTHER, GUEST]
    result = run('proxmox_storage_content', dict(node='core01', storage='local-zfs', content_type='images',
                                                 filename='vm-9900-disk-0', state='absent'))
    assert not result['changed']
    _delete(pve).assert_not_called()


def test_partial_name_does_not_match_guest_disk(pve, run):
    _list(pve).return_value = [GUEST]
    result = run('proxmox_storage_content', dict(node='core01', storage='local-zfs', filename='9900-disk-0',
                                                 state='absent'))
    assert not result['changed']
    _delete(pve).assert_not_called()


def test_iso_filename_matches_typed_volid(pve, run):
    iso = {'volid': 'local:iso/debian-13.iso', 'content': 'iso', 'format': 'iso', 'size': 700000000}
    _list(pve).side_effect = [[iso], []]
    _delete(pve).return_value = None
    _guests(pve)
    result = run('proxmox_storage_content', dict(node='core01', storage='local', content_type='iso',
                                                 filename='debian-13.iso', state='absent'))
    assert result['changed']
    _store(pve).content.assert_called_with('local:iso/debian-13.iso')


def test_volid_on_other_storage_fails(pve, run):
    result = run('proxmox_storage_content', dict(DELETE, volid='local:9900/vm-9900-disk-0.raw'))
    assert result['failed']
    _list(pve).assert_not_called()


# Delete

def test_delete_waits_for_task(pve, run):
    _list(pve).side_effect = [[VOL, GUEST], [GUEST]]
    _delete(pve).return_value = UPID
    _guests(pve)
    pve.task_status.side_effect = [task(UPID, status='running'), task(UPID)]
    result = run('proxmox_storage_content', DELETE)
    assert result['changed']
    _store(pve).content.assert_called_with(VOLID)
    _delete(pve).assert_called_once_with()
    assert result['upid'] == UPID
    assert result['task']['exitstatus'] == 'OK'
    assert pve.task_status.call_count == 2
    assert _list(pve).call_count == 2


def test_delete_fails_on_failed_task(pve, run):
    _list(pve).side_effect = [[VOL], [VOL]]
    _delete(pve).return_value = UPID
    _guests(pve)
    pve.task_status.return_value = task(UPID, exitstatus='zfs error: dataset is busy')
    pve.task_log.return_value = [{'n': 1, 't': 'zfs error: dataset is busy'}, {'n': 2, 't': 'TASK ERROR'}]
    result = run('proxmox_storage_content', DELETE)
    assert result['failed']
    assert 'dataset is busy' in result['msg']
    assert result['log'][-1] == 'TASK ERROR'
    assert result['upid'] == UPID


def test_delete_times_out(pve, run):
    _list(pve).return_value = [VOL]
    _delete(pve).return_value = UPID
    _guests(pve)
    pve.task_status.return_value = task(UPID, status='running')
    result = run('proxmox_storage_content', dict(DELETE, timeout=10))
    assert result['failed']
    assert 'Timed out' in result['msg']


def test_delete_fails_if_volume_still_listed(pve, run):
    _list(pve).side_effect = [[VOL], [VOL]]
    _delete(pve).return_value = UPID
    _guests(pve)
    pve.task_status.return_value = task(UPID)
    result = run('proxmox_storage_content', DELETE)
    assert result['failed']
    assert 'still listed' in result['msg']


def test_delete_absent_volume_reports_no_change(pve, run):
    _list(pve).return_value = [GUEST]
    result = run('proxmox_storage_content', DELETE)
    assert not result['changed']
    _delete(pve).assert_not_called()


def test_delete_refuses_referenced_volume(pve, run):
    _list(pve).return_value = [VOL]
    _guests(pve, [{'vmid': 9900, 'node': 'core01', 'type': 'qemu'}],
            {'qemu': {'scsi1': VOLID + ',size=1G', 'name': 'probe'}})
    result = run('proxmox_storage_content', DELETE)
    assert result['failed']
    assert result['references'] == [{'node': 'core01', 'type': 'qemu', 'vmid': 9900, 'key': 'scsi1'}]
    _delete(pve).assert_not_called()


def test_reference_check_is_exact(pve, run):
    _list(pve).side_effect = [[VOL], []]
    _delete(pve).return_value = UPID
    pve.task_status.return_value = task(UPID)
    _guests(pve, [{'vmid': 9901, 'node': 'core01', 'type': 'lxc'}],
            {'lxc': {'rootfs': 'local-zfs:vm-9900-disk-0-old,size=8G'}})
    result = run('proxmox_storage_content', DELETE)
    assert result['changed']
    assert result['references'] == []


def test_force_deletes_referenced_volume(pve, run):
    _list(pve).side_effect = [[VOL], []]
    _delete(pve).return_value = UPID
    pve.task_status.return_value = task(UPID)
    result = run('proxmox_storage_content', dict(DELETE, force=True))
    assert result['changed']
    pve.cluster.resources.get.assert_not_called()


def test_reference_check_error_fails(pve, run):
    _list(pve).return_value = [VOL]
    pve.cluster.resources.get.side_effect = Exception('403 Forbidden')
    result = run('proxmox_storage_content', DELETE)
    assert result['failed']
    _delete(pve).assert_not_called()


def test_delete_check_mode_does_not_write(pve, run):
    _list(pve).return_value = [VOL]
    _guests(pve)
    result = run('proxmox_storage_content', DELETE, check_mode=True)
    assert result['changed']
    assert result['volid'] == VOLID
    _delete(pve).assert_not_called()


# Upload

UPLOAD_UPID = 'UPID:core01:00002B20:0013E400:6757B4D0:imgcopy::root@pam:'


def test_upload_waits_for_task(pve, run, tmp_path):
    source = tmp_path / 'debian-13.iso'
    source.write_bytes(b'iso')
    _list(pve).return_value = [{'volid': 'local:iso/debian-13.iso.old', 'content': 'iso'}]
    _store(pve).upload.post.return_value = UPLOAD_UPID
    pve.task_status.return_value = task(UPLOAD_UPID)
    result = run('proxmox_storage_content', dict(node='core01', storage='local', content_type='iso',
                                                 source=str(source)))
    assert result['changed']
    assert result['volid'] == 'local:iso/debian-13.iso'
    assert result['task']['exitstatus'] == 'OK'


def test_upload_fails_on_failed_task(pve, run, tmp_path):
    source = tmp_path / 'debian-13.iso'
    source.write_bytes(b'iso')
    _list(pve).return_value = []
    _store(pve).upload.post.return_value = UPLOAD_UPID
    pve.task_status.return_value = task(UPLOAD_UPID, exitstatus='copy failed')
    result = run('proxmox_storage_content', dict(node='core01', storage='local', content_type='iso',
                                                 source=str(source)))
    assert result['failed']
    assert result['volid'] == 'local:iso/debian-13.iso'


def test_upload_existing_reports_no_change(pve, run, tmp_path):
    source = tmp_path / 'debian-13.iso'
    source.write_bytes(b'iso')
    _list(pve).return_value = [{'volid': 'local:iso/debian-13.iso', 'content': 'iso'}]
    result = run('proxmox_storage_content', dict(node='core01', storage='local', content_type='iso',
                                                 source=str(source)))
    assert not result['changed']
    _store(pve).upload.post.assert_not_called()
