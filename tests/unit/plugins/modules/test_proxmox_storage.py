# -*- coding: utf-8 -*-
# Copyright: (c) 2026, sfulmer
# GNU General Public License v3.0+ (see COPYING or https://www.gnu.org/licenses/gpl-3.0.txt)

from __future__ import absolute_import, division, print_function
__metaclass__ = type

"""Tests for proxmox_storage module."""

import pytest
from unittest.mock import MagicMock, patch

from tests.unit.conftest import set_module_args

MODULE_UTILS_PATH = (
    "ansible_collections.stevefulme1.proxmox.plugins.module_utils.proxmox"
)


def _run_module():
    from ansible_collections.stevefulme1.proxmox.plugins.modules import proxmox_storage

    with pytest.raises(SystemExit) as exc_info:
        proxmox_storage.main()
    return exc_info.value.code


class TestStorageCreateDirectory:
    """Creating directory-type storage."""

    @patch(MODULE_UTILS_PATH + ".ProxmoxAPI")
    def test_create_dir_storage(self, mock_api_cls, module_args):
        api = MagicMock()
        mock_api_cls.return_value = api
        # storage not found
        api.storage.return_value.get.side_effect = Exception("not found")

        module_args.update(
            storage="local-images",
            type="dir",
            path="/mnt/images",
            content=["images", "iso"],
            state="present",
        )
        set_module_args(module_args)
        rc = _run_module()

        assert rc == 0
        api.storage.post.assert_called_once()
        call_kwargs = api.storage.post.call_args[1]
        assert call_kwargs["storage"] == "local-images"
        assert call_kwargs["type"] == "dir"
        assert call_kwargs["path"] == "/mnt/images"
        assert call_kwargs["content"] == "images,iso"


class TestStorageCreateNFS:
    """Creating NFS storage."""

    @patch(MODULE_UTILS_PATH + ".ProxmoxAPI")
    def test_create_nfs_storage(self, mock_api_cls, module_args):
        api = MagicMock()
        mock_api_cls.return_value = api
        api.storage.return_value.get.side_effect = Exception("not found")

        module_args.update(
            storage="nfs-backup",
            type="nfs",
            server="192.168.1.100",
            export="/mnt/backup",
            content=["backup", "iso"],
            state="present",
        )
        set_module_args(module_args)
        rc = _run_module()

        assert rc == 0
        call_kwargs = api.storage.post.call_args[1]
        assert call_kwargs["type"] == "nfs"
        assert call_kwargs["server"] == "192.168.1.100"
        assert call_kwargs["export"] == "/mnt/backup"


class TestStorageCreateCIFS:
    """Creating CIFS storage."""

    @patch(MODULE_UTILS_PATH + ".ProxmoxAPI")
    def test_create_cifs_storage(self, mock_api_cls, module_args):
        api = MagicMock()
        mock_api_cls.return_value = api
        api.storage.return_value.get.side_effect = Exception("not found")

        module_args.update(
            storage="smb-share",
            type="cifs",
            server="fileserver.local",
            content=["backup"],
            state="present",
        )
        set_module_args(module_args)
        rc = _run_module()

        assert rc == 0
        call_kwargs = api.storage.post.call_args[1]
        assert call_kwargs["type"] == "cifs"
        assert call_kwargs["server"] == "fileserver.local"


class TestStorageDelete:
    """Removing an existing storage definition."""

    @patch(MODULE_UTILS_PATH + ".ProxmoxAPI")
    def test_delete_storage(self, mock_api_cls, module_args):
        api = MagicMock()
        mock_api_cls.return_value = api
        api.storage.return_value.get.return_value = {
            "storage": "nfs-backup",
            "type": "nfs",
        }

        module_args.update(storage="nfs-backup", state="absent")
        set_module_args(module_args)
        rc = _run_module()

        assert rc == 0
        api.storage.return_value.delete.assert_called_once()


class TestStorageIdempotent:
    """Storage already exists with matching config."""

    @patch(MODULE_UTILS_PATH + ".ProxmoxAPI")
    def test_no_change(self, mock_api_cls, module_args):
        api = MagicMock()
        mock_api_cls.return_value = api
        api.storage.return_value.get.return_value = {
            "storage": "local-images",
            "type": "dir",
            "path": "/mnt/images",
            "content": "images,iso",
        }

        module_args.update(
            storage="local-images",
            type="dir",
            path="/mnt/images",
            content=["images", "iso"],
            state="present",
        )
        set_module_args(module_args)
        rc = _run_module()

        assert rc == 0
        api.storage.post.assert_not_called()


# --- H-019: ZFS pool options, set comparison, diff ---------------------------
# GET /storage/{storage} on PVE 9 returns content and nodes as comma-separated
# strings in no fixed order, and booleans as integers.

from tests.unit.plugins.modules.stage4_fixtures import clock, pve, run  # noqa: E402,F401  pylint: disable=unused-import

LOCAL_ZFS = {'storage': 'local-zfs', 'type': 'zfspool', 'pool': 'rpool/data', 'content': 'rootdir,images',
             'nodes': 'core02,core01', 'sparse': 1, 'blocksize': '16k', 'digest': 'abc'}
ZFS_PARAMS = dict(storage='local-zfs', type='zfspool', pool='rpool/data', content=['images', 'rootdir'],
                  nodes=['core01', 'core02'], sparse=True, blocksize='16k')


class TestZfsPoolStorage:
    def test_reordered_content_and_nodes_is_no_change(self, pve, run):
        pve.storage.return_value.get.return_value = dict(LOCAL_ZFS)
        result = run('proxmox_storage', ZFS_PARAMS)
        assert not result['changed']
        pve.storage.return_value.put.assert_not_called()
        assert result['diff']['before'] == result['diff']['after']

    def test_create_sends_sparse_and_blocksize(self, pve, run):
        pve.storage.return_value.get.side_effect = Exception("storage 'local-zfs' does not exist")
        result = run('proxmox_storage', dict(ZFS_PARAMS, mountpoint='/rpool/data'))
        assert result['changed']
        pve.storage.post.assert_called_once_with(
            storage='local-zfs', type='zfspool', pool='rpool/data', blocksize='16k', mountpoint='/rpool/data',
            sparse=1, content='images,rootdir', nodes='core01,core02')

    def test_sparse_and_blocksize_round_trip(self, pve, run):
        # What the create above stores is read back unchanged: a rerun is no change.
        pve.storage.return_value.get.return_value = dict(LOCAL_ZFS, mountpoint='/rpool/data')
        result = run('proxmox_storage', dict(ZFS_PARAMS, mountpoint='/rpool/data'))
        assert not result['changed']

    def test_sparse_change_updates_only_that(self, pve, run):
        pve.storage.return_value.get.return_value = dict(LOCAL_ZFS, sparse=0)
        result = run('proxmox_storage', ZFS_PARAMS)
        assert result['changed']
        pve.storage.return_value.put.assert_called_once_with(sparse=1)
        assert result['diff']['before']['sparse'] is False
        assert result['diff']['after']['sparse'] is True

    def test_missing_sparse_means_false(self, pve, run):
        existing = dict(LOCAL_ZFS)
        del existing['sparse']
        pve.storage.return_value.get.return_value = existing
        result = run('proxmox_storage', dict(ZFS_PARAMS, sparse=False))
        assert not result['changed']

    def test_disable_zero_string_is_false(self, pve, run):
        pve.storage.return_value.get.return_value = dict(LOCAL_ZFS, disable='0')
        result = run('proxmox_storage', dict(ZFS_PARAMS, disable=False))
        assert not result['changed']

    def test_content_change(self, pve, run):
        pve.storage.return_value.get.return_value = dict(LOCAL_ZFS)
        result = run('proxmox_storage', dict(ZFS_PARAMS, content=['images']))
        assert result['changed']
        pve.storage.return_value.put.assert_called_once_with(content='images')

    def test_shared_refused_for_zfspool(self, pve, run):
        pve.storage.return_value.get.return_value = dict(LOCAL_ZFS)
        result = run('proxmox_storage', dict(ZFS_PARAMS, shared=False))
        assert result['failed']
        assert 'shared is not valid for zfspool' in result['msg']
        pve.storage.return_value.put.assert_not_called()

    def test_check_mode_does_not_write(self, pve, run):
        pve.storage.return_value.get.return_value = dict(LOCAL_ZFS, sparse=0)
        result = run('proxmox_storage', ZFS_PARAMS, check_mode=True)
        assert result['changed']
        pve.storage.return_value.put.assert_not_called()
