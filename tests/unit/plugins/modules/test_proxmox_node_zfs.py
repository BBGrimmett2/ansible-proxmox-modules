# -*- coding: utf-8 -*-
# Copyright: (c) 2026, sfulmer
# GNU General Public License v3.0+ (see COPYING or https://www.gnu.org/licenses/gpl-3.0.txt)

from __future__ import absolute_import, division, print_function
__metaclass__ = type

"""Tests for proxmox_node_zfs, proxmox_node_zfs_info (H-023) and proxmox_node_disks_info (H-024).

Pool detail follows PVE 9 GET /nodes/{node}/disks/zfs/{name}: the pool's own
entry is the root of 'children', with vdevs and leaves below it.
"""

from tests.unit.plugins.modules.stage4_fixtures import clock, pve, run, task  # noqa: F401  pylint: disable=unused-import

UPID = 'UPID:core01:00004B3C:0019D4E5:6757C3D4:zfscreate:tank:root@pam:'
A = 'nvme-Samsung_SSD_990_PRO_2TB_S7DNNJ0X123456'
B = 'nvme-Samsung_SSD_990_PRO_2TB_S7DNNJ0X654321'
POOLS = [{'name': 'rpool', 'size': 238370684928, 'alloc': 3510632448, 'free': 234860052480, 'frag': 1,
          'dedup': 1.0, 'health': 'ONLINE'},
         {'name': 'tank', 'size': 1992864825344, 'alloc': 1253376, 'free': 1992863571968, 'frag': 0,
          'dedup': 1.0, 'health': 'ONLINE'}]


def _leaf(name, read=0, write=0, cksum=0, state='ONLINE', msg=None):
    leaf = {'name': name, 'state': state, 'read': read, 'write': write, 'cksum': cksum, 'leaf': 1}
    if msg:
        leaf['msg'] = msg
    return leaf


TANK = {'name': 'tank', 'state': 'ONLINE', 'errors': 'No known data errors',
        'scan': 'scrub repaired 0B in 00:00:01 with 0 errors on Sun Dec  7 00:24:02 2026',
        'children': [{'name': 'tank', 'state': 'ONLINE', 'read': 0, 'write': 0, 'cksum': 0, 'leaf': 0,
                      'children': [{'name': 'mirror-0', 'state': 'ONLINE', 'read': 0, 'write': 0, 'cksum': 0,
                                    'leaf': 0, 'children': [_leaf(A), _leaf(B, cksum=3)]}]}]}
DISKS = [{'devpath': '/dev/nvme0n1', 'by_id_link': '/dev/disk/by-id/' + A, 'serial': 'S7DNNJ0X123456'},
         {'devpath': '/dev/nvme1n1', 'by_id_link': '/dev/disk/by-id/' + B, 'serial': 'S7DNNJ0X654321'},
         {'devpath': '/dev/sdb', 'by_id_link': '/dev/disk/by-id/ata-WDC_WD40EFRX_WD-1', 'serial': 'WD-1'}]
CREATE = dict(node='core01', name='tank', devices=['/dev/nvme0n1', '/dev/nvme1n1'], raidlevel='mirror',
              add_storage=False)


def _zfs(pve, pools=None, detail=None):
    disks = pve.nodes.return_value.disks
    disks.zfs.get.return_value = POOLS if pools is None else pools
    disks.zfs.return_value.get.return_value = TANK if detail is None else detail
    disks.list.get.return_value = DISKS
    disks.zfs.post.return_value = UPID
    pve.task_status.return_value = task(UPID)
    return disks


class TestNodeZfs:
    def test_list_error_fails_instead_of_creating(self, pve, run):
        disks = _zfs(pve)
        disks.zfs.get.side_effect = Exception('500 Internal Server Error: zpool list failed')
        result = run('proxmox_node_zfs', CREATE)
        assert result['failed']
        assert 'Failed to list ZFS pools' in result['msg']
        disks.zfs.post.assert_not_called()

    def test_existing_matching_pool_is_no_change(self, pve, run):
        disks = _zfs(pve)
        result = run('proxmox_node_zfs', CREATE)
        assert not result['changed']
        assert result['raidlevel'] == 'mirror'
        disks.zfs.post.assert_not_called()

    def test_by_id_devices_match(self, pve, run):
        _zfs(pve)
        result = run('proxmox_node_zfs', dict(CREATE, devices=['/dev/disk/by-id/' + B, '/dev/disk/by-id/' + A]))
        assert not result['changed']

    def test_partition_leaves_match(self, pve, run):
        detail = dict(TANK, children=[dict(TANK['children'][0], children=[
            dict(TANK['children'][0]['children'][0], children=[_leaf('nvme0n1p1'), _leaf(B + '-part1')])])])
        _zfs(pve, detail=detail)
        result = run('proxmox_node_zfs', CREATE)
        assert not result['changed']

    def test_raidlevel_mismatch_fails(self, pve, run):
        disks = _zfs(pve)
        result = run('proxmox_node_zfs', dict(CREATE, raidlevel='raidz'))
        assert result['failed']
        assert "raidlevel is 'mirror'" in result['msg']
        disks.zfs.post.assert_not_called()

    def test_device_mismatch_fails(self, pve, run):
        _zfs(pve)
        result = run('proxmox_node_zfs', dict(CREATE, devices=['/dev/nvme0n1', '/dev/sdb']))
        assert result['failed']
        assert '/dev/sdb' in result['msg']
        assert B in result['msg']

    def test_create_with_wait(self, pve, run):
        disks = _zfs(pve, pools=POOLS[:1])
        pve.task_status.side_effect = [task(UPID, status='running'), task(UPID)]
        result = run('proxmox_node_zfs', dict(CREATE, wait=True))
        assert result['changed']
        disks.zfs.post.assert_called_once_with(name='tank', raidlevel='mirror', devices='/dev/nvme0n1 /dev/nvme1n1',
                                               add_storage=0)
        assert result['task']['exitstatus'] == 'OK'

    def test_create_without_wait_does_not_poll(self, pve, run):
        _zfs(pve, pools=POOLS[:1])
        result = run('proxmox_node_zfs', CREATE)
        assert result['upid'] == UPID
        pve.task_status.assert_not_called()

    def test_failed_create_task_fails(self, pve, run):
        _zfs(pve, pools=POOLS[:1])
        pve.task_status.return_value = task(UPID, exitstatus="unable to create zfs pool: /dev/nvme0n1 is in use")
        result = run('proxmox_node_zfs', dict(CREATE, wait=True))
        assert result['failed']
        assert 'in use' in result['msg']

    def test_check_mode_does_not_create(self, pve, run):
        disks = _zfs(pve, pools=POOLS[:1])
        result = run('proxmox_node_zfs', CREATE, check_mode=True)
        assert result['changed']
        disks.zfs.post.assert_not_called()


class TestNodeZfsInfo:
    def test_lists_pools(self, pve, run):
        _zfs(pve)
        result = run('proxmox_node_zfs_info', dict(node='core01'))
        assert result['pools'] == POOLS
        assert 'pool' not in result

    def test_pool_detail(self, pve, run):
        _zfs(pve)
        result = run('proxmox_node_zfs_info', dict(node='core01', name='tank'))
        pool = result['pool']
        assert result['exists']
        assert pool['state'] == 'ONLINE'
        assert pool['raidlevel'] == 'mirror'
        assert pool['devices'] == [A, B]
        assert pool['error_totals'] == {'read': 0, 'write': 0, 'cksum': 3}
        assert [v['name'] for v in pool['vdevs']] == ['tank', 'mirror-0', A, B]
        assert pool['vdevs'][3]['parent'] == 'tank/mirror-0'

    def test_missing_pool(self, pve, run):
        disks = _zfs(pve)
        result = run('proxmox_node_zfs_info', dict(node='core01', name='nope'))
        assert result['exists'] is False
        assert result['pool'] == {}
        disks.zfs.return_value.get.assert_not_called()

    def test_raid10_and_logs(self, pve, run):
        detail = {'name': 'tank', 'state': 'ONLINE', 'children': [
            {'name': 'tank', 'children': [
                {'name': 'mirror-0', 'children': [_leaf('sda'), _leaf('sdb')]},
                {'name': 'mirror-1', 'children': [_leaf('sdc'), _leaf('sdd')]},
                {'name': 'logs', 'children': [_leaf('nvme0n1')]}]}]}
        _zfs(pve, detail=detail)
        result = run('proxmox_node_zfs_info', dict(node='core01', name='tank'))
        assert result['pool']['raidlevel'] == 'raid10'
        assert result['pool']['devices'] == ['sda', 'sdb', 'sdc', 'sdd']

    def test_list_error_fails(self, pve, run):
        _zfs(pve).zfs.get.side_effect = Exception('timeout')
        result = run('proxmox_node_zfs_info', dict(node='core01'))
        assert result['failed']


class TestNodeDisksInfo:
    def test_defaults_send_nothing(self, pve, run):
        pve.nodes.return_value.disks.list.get.return_value = DISKS
        run('proxmox_node_disks_info', dict(node='core01'))
        pve.nodes.return_value.disks.list.get.assert_called_once_with()

    def test_include_partitions_and_skipsmart(self, pve, run):
        pve.nodes.return_value.disks.list.get.return_value = DISKS
        result = run('proxmox_node_disks_info', dict(node='core01', include_partitions=True, skipsmart=True))
        pve.nodes.return_value.disks.list.get.assert_called_once_with(**{'include-partitions': 1, 'skipsmart': 1})
        assert result['disks'] == DISKS
