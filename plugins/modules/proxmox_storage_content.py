#!/usr/bin/python
# -*- coding: utf-8 -*-
# Copyright: (c) 2026, sfulmer
# GNU General Public License v3.0+ (see COPYING or https://www.gnu.org/licenses/gpl-3.0.txt)

from __future__ import absolute_import, division, print_function
__metaclass__ = type

DOCUMENTATION = r'''
---
module: proxmox_storage_content
short_description: Manage storage content in Proxmox VE
description:
  - Allocate, upload or delete disk images, ISOs, and templates on Proxmox VE storage.
  - Uses the C(/nodes/{node}/storage/{storage}/content) API endpoint.
  - With O(size) and no O(source), allocates an empty volume (the API equivalent of C(pvesm alloc)) with
    C(POST /nodes/{node}/storage/{storage}/content). Only C(images) and C(rootdir) volumes can be allocated.
    An existing volume of the same name, owner, size and format reports no change. A different size or format
    fails; the module never resizes or converts a volume.
  - With O(source), uploads a file from the Ansible controller via multipart form upload and waits for the
    upload task.
  - Content is identified by its exact volume ID, never by a partial name. Give O(volid), or O(filename), in which case
    the volume ID is C(<storage>:<filename>), C(<storage>:<content_type>/<filename>) for C(iso), C(vztmpl) and
    C(snippets), or C(<storage>:<vmid>/<filename>) for images on file-based storage.
  - With O(state=absent), the module waits for the delete task, fails if the task fails, then checks that the
    volume is gone. It refuses to delete a volume that a guest configuration references unless O(force=true).
  - Errors listing the storage content fail the module.
  - In check mode the module reports the volume ID it would create or delete and changes nothing.
version_added: "1.0.0"
author:
  - Steve Fulmer (@stevefulme1)
extends_documentation_fragment:
  - stevefulme1.proxmox.proxmox
options:
  node:
    description:
      - The Proxmox VE node name.
    type: str
    required: true
  storage:
    description:
      - The storage identifier.
    type: str
    required: true
  content_type:
    description:
      - The content type of the file.
      - Required when O(state=present). Must be C(images) or C(rootdir) to allocate a volume with O(size).
    type: str
    choices: ['iso', 'vztmpl', 'images', 'rootdir', 'snippets']
  filename:
    description:
      - The filename, as it appears in the Proxmox storage, without the C(<storage>:) prefix.
      - For allocation, the volume name, for example C(vm-9900-disk-0). File-based storage expects an extension
        that matches O(format), for example C(vm-9900-disk-0.raw).
      - For uploads, derived from the source path basename if not specified.
      - With O(state=absent), give this or O(volid).
    type: str
  volid:
    description:
      - The exact volume ID to delete, for example C(local-zfs:vm-9900-disk-0) or C(local:iso/debian.iso).
      - Only with O(state=absent). Must start with C(<storage>:).
    type: str
  vmid:
    description:
      - The guest ID that owns the volume.
      - Required to allocate a volume with O(size).
      - With O(filename), also used to find images on file-based storage (C(<storage>:<vmid>/<filename>)).
    type: int
  size:
    description:
      - Allocate a volume of this size. A number with a C(K), C(M), C(G) or C(T) suffix (powers of 1024,
        C(iB) optional), or bytes without a suffix. Must be a whole number of KiB.
      - Mutually exclusive with O(source).
    type: str
  format:
    description:
      - The format of an allocated volume.
      - Only used with O(size).
    type: str
    choices: ['raw', 'qcow2', 'subvol', 'vmdk']
    default: raw
  source:
    description:
      - Local path on the Ansible controller of the file to upload.
      - With O(state=present), give this or O(size).
    type: path
  force:
    description:
      - Delete the volume even if a guest configuration references it.
      - Skips the check that reads every guest configuration in the cluster.
    type: bool
    default: false
  timeout:
    description:
      - Seconds to wait for the delete or upload task.
    type: int
    default: 120
  state:
    description:
      - Whether the content should be present or absent.
    type: str
    choices: ['present', 'absent']
    default: present
'''

EXAMPLES = r'''
- name: Allocate a 1 GiB raw volume for guest 9900
  stevefulme1.proxmox.proxmox_storage_content:
    api_host: proxmox.example.com
    api_user: root@pam
    api_password: secret
    node: pve1
    storage: local-zfs
    content_type: images
    vmid: 9900
    filename: vm-9900-disk-0
    size: 1G
    state: present

- name: Delete that volume
  stevefulme1.proxmox.proxmox_storage_content:
    api_host: proxmox.example.com
    api_user: root@pam
    api_password: secret
    node: pve1
    storage: local-zfs
    volid: local-zfs:vm-9900-disk-0
    state: absent

- name: Upload an ISO to storage
  stevefulme1.proxmox.proxmox_storage_content:
    api_host: proxmox.example.com
    api_user: root@pam
    api_password: secret
    node: pve1
    storage: local
    content_type: iso
    source: /tmp/ubuntu-22.04.iso
    state: present

- name: Delete an ISO from storage
  stevefulme1.proxmox.proxmox_storage_content:
    api_host: proxmox.example.com
    api_user: root@pam
    api_password: secret
    node: pve1
    storage: local
    content_type: iso
    filename: ubuntu-22.04.iso
    state: absent
'''

RETURN = r'''
volid:
  description:
    - The volume ID of the allocated, uploaded, deleted or identified content.
    - In check mode, the volume ID that would be created or deleted.
  returned: when the content exists, existed, or would be created
  type: str
  sample: "local-zfs:vm-9900-disk-0"
content:
  description: The storage content entry of the volume (before deletion, for O(state=absent)).
  returned: when the content exists or existed
  type: dict
  sample: {"volid": "local-zfs:vm-9900-disk-0", "vmid": 9900, "size": 1073741824, "format": "raw"}
upid:
  description: The task ID of the delete or upload, when the API returned one.
  returned: when a task ran
  type: str
task:
  description: The final status of that task.
  returned: when a task ran
  type: dict
references:
  description: The guests whose configuration references the volume (C(node), C(type), C(vmid), C(key)).
  returned: with O(state=absent) when the volume exists and O(force=false)
  type: list
  elements: dict
'''

import os
import re

from ansible_collections.stevefulme1.proxmox.plugins.module_utils import _cluster as cl
from ansible_collections.stevefulme1.proxmox.plugins.module_utils.proxmox import ProxmoxModule

ALLOC_TYPES = ('images', 'rootdir')
PATH_TYPES = ('iso', 'vztmpl', 'snippets')
# Storage types whose image volume IDs are '<storage>:<vmid>/<filename>'.
FILE_STORAGE_TYPES = ('dir', 'nfs', 'cifs', 'glusterfs', 'cephfs', 'btrfs')
OWNER_RE = re.compile(r'^(?:vm|base|subvol|basevol)-(\d+)-')
SIZE_RE = re.compile(r'^\s*(\d+)\s*(?:([KMGT])(?:i?B)?)?\s*$', re.IGNORECASE)
UNITS = {None: 1, 'K': 1024, 'M': 1024 ** 2, 'G': 1024 ** 3, 'T': 1024 ** 4}


def parse_size(text):
    """Bytes for a size option ('1G', '512M', '1073741824'); raise ValueError if invalid."""
    match = SIZE_RE.match(str(text))
    if not match:
        raise ValueError(text)
    unit = match.group(2).upper() if match.group(2) else None
    size = int(match.group(1)) * UNITS[unit]
    if size <= 0 or size % 1024:
        raise ValueError(text)
    return size


def owner_vmid(filename, vmid):
    if vmid is not None:
        return vmid
    match = OWNER_RE.match(filename or '')
    return int(match.group(1)) if match else None


def candidate_volids(storage, content_type, filename, vmid):
    """The exact volume IDs filename can stand for, in this storage."""
    prefix = storage + ':'
    candidates = [prefix + filename]
    types = [content_type] if content_type else list(PATH_TYPES)
    for ctype in types:
        if ctype in PATH_TYPES:
            candidates.append('%s%s/%s' % (prefix, ctype, filename))
    owner = owner_vmid(filename, vmid)
    if owner is not None and content_type not in PATH_TYPES and '/' not in filename:
        candidates.append('%s%s/%s' % (prefix, owner, filename))
    return candidates


def list_content(module, api, node, storage, content_type):
    params = {}
    if content_type:
        params['content'] = content_type
    try:
        contents = api.nodes(node).storage(storage).content.get(**params)
    except Exception as e:
        module.fail_json(msg="Failed to list the content of storage '%s' on node '%s': %s" % (storage, node, e))
    if not isinstance(contents, list):
        module.fail_json(msg="Unexpected content listing for storage '%s': %r" % (storage, contents))
    return contents


def find_content(module, api, node, storage, content_type, volids):
    """The content entry whose volid is exactly one of volids, or None. Fails on a listing error."""
    matches = [item for item in list_content(module, api, node, storage, content_type)
               if isinstance(item, dict) and item.get('volid') in volids]
    if len(matches) > 1:
        module.fail_json(msg='More than one volume matches: %s. Give volid to choose one.'
                         % ', '.join(sorted(m['volid'] for m in matches)))
    return matches[0] if matches else None


def _volume_of(value):
    """The volume ID of a guest disk option value ('local-zfs:vm-1-disk-0,size=1G')."""
    if not isinstance(value, str):
        return None
    first = value.split(',', 1)[0].strip()
    if first.startswith('volume='):
        first = first[len('volume='):]
    return first


def guest_references(module, api, volid):
    """Guests whose current configuration references volid: [{'node', 'type', 'vmid', 'key'}]."""
    try:
        guests = api.cluster.resources.get(type='vm')
    except Exception as e:
        module.fail_json(msg='Failed to list guests to check references to %s: %s. Use force=true to skip the '
                             'check.' % (volid, e), volid=volid)
    found = []
    for guest in guests or []:
        gtype = guest.get('type')
        if gtype not in ('qemu', 'lxc') or guest.get('vmid') is None:
            continue
        node = guest.get('node')
        try:
            config = getattr(api.nodes(node), gtype)(guest['vmid']).config.get()
        except Exception as e:
            module.fail_json(msg='Failed to read the configuration of %s %s on %s to check references to %s: %s. '
                                 'Use force=true to skip the check.' % (gtype, guest['vmid'], node, volid, e),
                             volid=volid)
        for key, value in sorted((config or {}).items()):
            if _volume_of(value) == volid:
                found.append(dict(node=node, type=gtype, vmid=guest['vmid'], key=key))
    return found


def wait_if_task(proxmox_module, upid, timeout, what, **extra):
    """Wait for upid if the API returned a task ID; return the task status or None."""
    if isinstance(upid, str) and upid.startswith('UPID:'):
        return cl.wait_for_task(proxmox_module, upid, timeout, what, **extra)
    return None


def predicted_volid(module, api, storage, filename, vmid):
    """The volume ID allocation would return (for check mode)."""
    try:
        config = api.storage(storage).get()
    except Exception as e:
        module.fail_json(msg="Failed to read the configuration of storage '%s': %s" % (storage, e))
    if (config or {}).get('type') in FILE_STORAGE_TYPES:
        return '%s:%s/%s' % (storage, vmid, filename)
    return '%s:%s' % (storage, filename)


def absent(proxmox_module, api, params):
    module = proxmox_module.module
    node, storage = params['node'], params['storage']
    if params['volid']:
        volids = [params['volid']]
    else:
        volids = candidate_volids(storage, params['content_type'], params['filename'], params['vmid'])
    existing = find_content(module, api, node, storage, params['content_type'], volids)
    if existing is None:
        module.exit_json(changed=False, msg='No volume %s.' % ' or '.join(volids))

    volid = existing['volid']
    result = dict(volid=volid, content=existing)
    if not params['force']:
        refs = guest_references(module, api, volid)
        result['references'] = refs
        if refs:
            module.fail_json(msg='Refusing to delete %s: referenced by %s. Use force=true to delete it anyway.' % (
                volid, ', '.join('%s %s (%s)' % (r['type'], r['vmid'], r['key']) for r in refs)), **result)

    diff = dict(before=dict(volid=volid), after=dict())
    if module.check_mode:
        module.exit_json(changed=True, msg='%s would be deleted.' % volid, diff=diff, **result)

    try:
        upid = api.nodes(node).storage(storage).content(volid).delete()
    except Exception as e:
        module.fail_json(msg="Failed to delete '%s': %s" % (volid, e), **result)
    task = wait_if_task(proxmox_module, upid, params['timeout'], 'volume delete', **result)
    if task is not None:
        result.update(upid=upid, task=task)

    if find_content(module, api, node, storage, params['content_type'], [volid]) is not None:
        module.fail_json(msg='%s is still listed after the delete.' % volid, **result)
    module.exit_json(changed=True, msg='%s was deleted.' % volid, diff=diff, **result)


def allocate(proxmox_module, api, params):
    module = proxmox_module.module
    node, storage, filename, vmid = params['node'], params['storage'], params['filename'], params['vmid']
    if params['content_type'] not in ALLOC_TYPES:
        module.fail_json(msg='Allocating a volume with size needs content_type images or rootdir, got %s.'
                         % params['content_type'])
    if vmid is None or not filename:
        module.fail_json(msg='Allocating a volume with size needs vmid and filename.')
    try:
        size = parse_size(params['size'])
    except ValueError:
        module.fail_json(msg="size '%s' is not a size: give a whole number of KiB, such as 1G, 512M or 1048576K."
                         % params['size'])
    fmt = params['format']

    existing = find_content(module, api, node, storage, params['content_type'],
                            candidate_volids(storage, params['content_type'], filename, vmid))
    if existing is not None:
        result = dict(volid=existing['volid'], content=existing)
        problems = []
        if existing.get('vmid') is not None and cl.as_int(existing.get('vmid')) != vmid:
            problems.append('it belongs to guest %s, not %s' % (existing.get('vmid'), vmid))
        if cl.as_int(existing.get('size')) != size:
            problems.append('its size is %s bytes, not %s' % (existing.get('size'), size))
        if existing.get('format') and existing.get('format') != fmt:
            problems.append("its format is '%s', not '%s'" % (existing.get('format'), fmt))
        if problems:
            module.fail_json(msg='%s exists but %s. The module does not resize or convert volumes.' % (
                existing['volid'], '; '.join(problems)), **result)
        module.exit_json(changed=False, msg='%s exists.' % existing['volid'], **result)

    if module.check_mode:
        volid = predicted_volid(module, api, storage, filename, vmid)
        module.exit_json(changed=True, volid=volid, msg='%s would be allocated.' % volid,
                         diff=dict(before=dict(), after=dict(volid=volid, size=size, format=fmt)))

    try:
        volid = api.nodes(node).storage(storage).content.post(
            vmid=vmid, filename=filename, size=str(size // 1024), format=fmt)
    except Exception as e:
        module.fail_json(msg="Failed to allocate '%s' on storage '%s': %s" % (filename, storage, e))
    if not isinstance(volid, str) or not volid.startswith(storage + ':'):
        module.fail_json(msg='Unexpected allocation result: %r' % (volid,))
    created = find_content(module, api, node, storage, params['content_type'], [volid])
    if created is None:
        module.fail_json(msg='%s was allocated but is not listed in the storage content.' % volid, volid=volid)
    module.exit_json(changed=True, volid=volid, content=created, msg='%s was allocated.' % volid,
                     diff=dict(before=dict(), after=dict(volid=volid, size=size, format=fmt)))


def upload(proxmox_module, api, params):
    module = proxmox_module.module
    node, storage, content_type, source = params['node'], params['storage'], params['content_type'], params['source']
    filename = params['filename'] or os.path.basename(source)
    volids = candidate_volids(storage, content_type, filename, params['vmid'])
    existing = find_content(module, api, node, storage, content_type, volids)
    if existing is not None:
        module.exit_json(changed=False, volid=existing['volid'], content=existing)

    if not os.path.isfile(source):
        module.fail_json(msg="Source file not found: %s" % source)

    volid = "%s:%s/%s" % (storage, content_type, filename)
    if module.check_mode:
        module.exit_json(changed=True, volid=volid)

    try:
        with open(source, 'rb') as fh:
            upid = api.nodes(node).storage(storage).upload.post(content=content_type, filename=fh)
    except Exception as e:
        module.fail_json(msg="Failed to upload '%s': %s" % (source, e))
    task = wait_if_task(proxmox_module, upid, params['timeout'], 'upload', volid=volid)
    result = dict(volid=volid, upid=upid)
    if task is not None:
        result['task'] = task
    module.exit_json(changed=True, **result)


def main():
    module_args = dict(
        node=dict(type='str', required=True),
        storage=dict(type='str', required=True),
        content_type=dict(type='str', choices=['iso', 'vztmpl', 'images', 'rootdir', 'snippets']),
        filename=dict(type='str'),
        volid=dict(type='str'),
        vmid=dict(type='int'),
        size=dict(type='str'),
        format=dict(type='str', default='raw', choices=['raw', 'qcow2', 'subvol', 'vmdk']),
        source=dict(type='path'),
        force=dict(type='bool', default=False),
        timeout=dict(type='int', default=120),
        state=dict(type='str', default='present', choices=['present', 'absent']),
    )

    proxmox = ProxmoxModule(
        argument_spec=module_args,
        required_if=[
            ('state', 'present', ['content_type']),
            ('state', 'present', ['source', 'size'], True),
            ('state', 'absent', ['filename', 'volid'], True),
        ],
        mutually_exclusive=[['source', 'size'], ['filename', 'volid']],
    )
    module = proxmox.module
    params = module.params

    if params['volid'] is not None:
        if params['state'] != 'absent':
            module.fail_json(msg='volid is only used with state=absent; give filename to allocate or upload.')
        if not params['volid'].startswith(params['storage'] + ':'):
            module.fail_json(msg="volid '%s' is not on storage '%s'." % (params['volid'], params['storage']))
    if params['filename'] is not None and ':' in params['filename']:
        module.fail_json(msg="filename '%s' includes a storage; give it as volid instead." % params['filename'])

    api = proxmox.get_api()
    if params['state'] == 'absent':
        absent(proxmox, api, params)
    elif params['size'] is not None:
        allocate(proxmox, api, params)
    else:
        upload(proxmox, api, params)


if __name__ == '__main__':
    main()
