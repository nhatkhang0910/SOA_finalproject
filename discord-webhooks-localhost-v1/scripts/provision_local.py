"""Create the four optional Discord resources once, without retrying uncertain POSTs."""
import ctypes
import json
import os
from pathlib import Path
import re
import stat
import tempfile

import httpx

CHANNEL_KEYS = ('CHANNEL_ID', 'LEAVE_CATEGORY_ID', 'SHIFT_INVITATION_CATEGORY_ID', 'STAFFING_CHANNEL_ID')
_RESOURCES = (('soa-demo', 0, 'soa-local-setup:default'), ('SOA-Don-Nghi', 4, None),
              ('SOA-Ca-Thay', 4, None), ('canh-bao-ca-truc', 0, 'soa-local-setup:staffing'))
_PERMISSIONS = {1: 'Create Invite', 16: 'Manage Channels', 1024: 'View Channel', 2048: 'Send Messages',
                16384: 'Embed Links', 65536: 'Read Message History', 268435456: 'Manage Roles'}
_LIMIT = 1024 * 1024


class ProvisionError(Exception):
    """An error safe to display without credentials or Discord response bodies."""


def _id(value):
    return isinstance(value, str) and re.fullmatch(r'[0-9]{1,24}', value) is not None


def _checked_path(root, path):
    for part in (path, *path.parents):
        if part == root:
            break
        if part.is_symlink() or part.is_junction():
            raise ProvisionError('Đường dẫn cấu hình không được là symlink hoặc junction.')
    if not path.resolve().is_relative_to(root):
        raise ProvisionError('Đường dẫn cấu hình nằm ngoài thư mục demo.')
    return path


def _atomic_write(path, data):
    descriptor, temporary = tempfile.mkstemp(prefix='.' + path.name + '-', dir=path.parent)
    try:
        with os.fdopen(descriptor, 'wb') as stream:
            stream.write(data)
            stream.flush()
            os.fsync(stream.fileno())
        if path.exists():
            os.chmod(temporary, stat.S_IMODE(path.stat().st_mode))
        if os.name == 'nt' and path.exists():
            # ReplaceFile preserves the existing Windows file's ACL as well as atomic replacement.
            replace = ctypes.WinDLL('kernel32', use_last_error=True).ReplaceFileW
            replace.argtypes = [ctypes.c_wchar_p, ctypes.c_wchar_p, ctypes.c_wchar_p,
                                ctypes.c_uint32, ctypes.c_void_p, ctypes.c_void_p]
            replace.restype = ctypes.c_int
            if not replace(str(path), temporary, None, 0, None, None):
                raise OSError(ctypes.get_last_error(), 'Atomic replacement failed')
        else:
            os.replace(temporary, path)
    finally:
        if os.path.exists(temporary):
            os.unlink(temporary)


def _patch_env(root, key, value):
    path = _checked_path(root, root / '.env')
    raw = path.read_bytes()
    text = raw.decode('utf-8-sig')
    lines = text.splitlines(keepends=True)
    pattern = re.compile(r'^(\s*(?:export[ \t]+)?DISCORD_' + key + r'[ \t]*=)(.*?)(\r?\n)?$')
    found = False
    for index, line in enumerate(lines):
        match = pattern.fullmatch(line)
        if not match:
            continue
        found = True
        body = match[2]
        blank = re.fullmatch(r"(?:[ \t]*\"[ \t]*\"|[ \t]*'[ \t]*'|)([ \t]*(?:#.*)?)", body)
        if blank:
            if value is not None:
                lines[index] = match[1] + value + blank[1] + (match[3] or '')
        elif value is None or not re.fullmatch(r"(?:" + value + r"|'" + value + r"'|\"" + value + r'\")[ \t]*(?:#.*)?', body.lstrip(' \t')):
            raise ProvisionError('DISCORD_' + key + ' đã thay đổi trong .env; kiểm tra thủ công trước khi chạy lại.')
    if value is None:
        return
    if not found:
        newline = '\r\n' if '\r\n' in text else '\n'
        if lines and not lines[-1].endswith(('\r', '\n')):
            lines[-1] += newline
        lines.append('DISCORD_' + key + '=' + value + newline)
    result = ''.join(lines).encode('utf-8')
    if raw.startswith(b'\xef\xbb\xbf'):
        result = b'\xef\xbb\xbf' + result
    if result != raw:
        _checked_path(root, path)
        _atomic_write(path, result)


def _json(response, status):
    if response.status_code not in status:
        raise ProvisionError('Discord từ chối thiết lập (HTTP ' + str(response.status_code) + ').')
    if len(response.content) > _LIMIT:
        raise ProvisionError('Phản hồi Discord quá lớn; kiểm tra thủ công trước khi thử lại.')
    try:
        return response.json()
    except (ValueError, UnicodeError):
        raise ProvisionError('Phản hồi Discord không hợp lệ; kiểm tra thủ công trước khi thử lại.') from None


def _overwrites(value):
    if not isinstance(value, list) or len(value) > 100:
        return None
    result = []
    for entry in value:
        if (not isinstance(entry, dict) or not _id(entry.get('id'))
                or type(entry.get('type')) is not int or entry['type'] not in (0, 1)):
            return None
        try:
            allow, deny = int(entry['allow']), int(entry['deny'])
        except (ValueError, TypeError, KeyError):
            return None
        if min(allow, deny) < 0 or max(allow, deny) >= 2 ** 64:
            return None
        result.append((entry['id'], entry['type'], allow, deny))
    return sorted(result) if len(set((r[0], r[1]) for r in result)) == len(result) else None


def _matches(channel, payload, guild):
    return (channel.get('guild_id', guild) == guild and _id(channel.get('id'))
            and type(channel.get('type')) is int and channel['type'] == payload['type']
            and channel.get('name') == payload['name'] and channel.get('parent_id') is None
            and (payload['type'] == 4 or channel.get('topic') == payload['topic'])
            and _overwrites(channel.get('permission_overwrites')) == _overwrites(payload['permission_overwrites']))


def ensure_channels(root: Path, config: dict, client: httpx.Client) -> dict:
    """Preserve manual IDs; create/adopt missing resources and persist each result immediately."""
    result = dict(config)
    if all(result.get('DISCORD_' + key) for key in CHANNEL_KEYS):
        return result
    root = root.resolve()
    state_path = _checked_path(root, root / '.local' / 'discord-setup.json')
    env_path = _checked_path(root, root / '.env')
    guild, application = config['DISCORD_GUILD_ID'], config['DISCORD_APPLICATION_ID']
    operators = sorted(set(role.strip() for role in config['DISCORD_OPERATOR_ROLE_IDS'].split(',')))
    binding = {'version': 1, 'guild_id': guild, 'application_id': application, 'operator_role_ids': operators}
    state = {**binding, 'resources': {}}
    headers = {'Authorization': 'Bot ' + config['DISCORD_BOT_TOKEN']}
    base = 'https://discord.com/api/v10/guilds/' + guild

    def save_state():
        _checked_path(root, state_path)
        _atomic_write(state_path, json.dumps(state, ensure_ascii=True).encode('utf-8'))

    def get(suffix):
        return _json(client.get(base + suffix, headers=headers, follow_redirects=False), (200,))

    try:
        if state_path.exists():
            if state_path.stat().st_size > _LIMIT:
                raise ProvisionError('Trạng thái Discord local không hợp lệ; kiểm tra thủ công.')
            previous = json.loads(state_path.read_text(encoding='utf-8'))
            if not isinstance(previous, dict) or any(previous.get(k) != v for k, v in binding.items()):
                raise ProvisionError('Trạng thái Discord local thuộc server, bot hoặc Operators khác; kiểm tra thủ công.')
            records = previous.get('resources')
            if not isinstance(records, dict) or set(records) - set(CHANNEL_KEYS):
                raise ProvisionError('Trạng thái Discord local không hợp lệ; kiểm tra thủ công.')
            for key, record in records.items():
                if (not isinstance(record, dict) or record.get('name') != _RESOURCES[CHANNEL_KEYS.index(key)][0]
                        or record.get('status') not in ('pending', 'unknown', 'complete', 'failed')
                        or ('id' in record and not _id(record['id']))):
                    raise ProvisionError('Trạng thái Discord local không hợp lệ; kiểm tra thủ công.')
                state['resources'][key] = {k: record[k] for k in ('name', 'status', 'id') if k in record}
        # Read and validate all inputs before the first network mutation.
        for key in CHANNEL_KEYS:
            if not result.get('DISCORD_' + key):
                _patch_env(root, key, None)
        channels, roles, member = get('/channels'), get('/roles'), get('/members/' + application)
        if (not isinstance(channels, list) or len(channels) > 500 or not all(isinstance(c, dict) for c in channels)
                or not isinstance(roles, list) or len(roles) > 1000 or not all(isinstance(r, dict) for r in roles)
                or not isinstance(member, dict) or not isinstance(member.get('user'), dict)
                or member['user'].get('id') != application or not isinstance(member.get('roles'), list)
                or not all(_id(role) for role in member['roles'])):
            raise ProvisionError('Không xác minh được kênh, role hoặc thành viên bot trong Discord.')
        role_map = {r.get('id'): r for r in roles if _id(r.get('id'))}
        if guild not in role_map or guild in operators or any(role not in role_map for role in operators):
            raise ProvisionError('DISCORD_OPERATOR_ROLE_IDS phải là các role Operators hiện có trong server.')
        permissions = 0
        for role in [guild, *member['roles']]:
            if role not in role_map or not re.fullmatch(r'[0-9]{1,20}', str(role_map[role].get('permissions', ''))):
                raise ProvisionError('Không xác minh được quyền của bot trong server.')
            permissions |= int(role_map[role]['permissions'])
        missing = [name for bit, name in _PERMISSIONS.items() if not permissions & bit]
        if not permissions & 8 and missing:
            raise ProvisionError('Bot thiếu quyền trong server: ' + ', '.join(missing) + '.')
        payloads, existing = {}, {}
        for key, (name, kind, topic) in zip(CHANNEL_KEYS, _RESOURCES):
            private = key != 'CHANNEL_ID'
            overwrites = [{'id': guild, 'type': 0, 'allow': '0' if private else '68608', 'deny': '1024' if private else '0'}]
            if private:
                overwrites += [{'id': role, 'type': 0, 'allow': '68608', 'deny': '0'} for role in operators]
            overwrites += [{'id': application, 'type': 1, 'allow': '85009', 'deny': '0'}]
            payload = {'name': name, 'type': kind, 'parent_id': None, 'permission_overwrites': overwrites}
            if topic is not None:
                payload['topic'] = topic
            payloads[key] = payload
            provided = result.get('DISCORD_' + key)
            if provided:
                matches = [c for c in channels if c.get('id') == provided]
                if (len(matches) != 1 or type(matches[0].get('type')) is not int
                        or matches[0]['type'] != kind or matches[0].get('guild_id', guild) != guild):
                    raise ProvisionError('DISCORD_' + key + ' không phải kênh đúng loại trong server đã chọn.')
                continue
            matches = [c for c in channels if c.get('name') == name]
            if len(matches) > 1 or (matches and not _matches(matches[0], payload, guild)):
                raise ProvisionError('Kênh trùng tên không khớp thiết lập local; điền DISCORD_' + key + ' thủ công.')
            if matches:
                existing[key] = matches[0]
            elif state['resources'].get(key, {}).get('status') in ('pending', 'unknown', 'complete'):
                raise ProvisionError('Lần tạo kênh trước chưa xác định kết quả; kiểm tra Discord thủ công trước khi chạy lại.')
        state_path.parent.mkdir(exist_ok=True)
        for key in CHANNEL_KEYS:
            if result.get('DISCORD_' + key):
                continue
            payload = payloads[key]
            channel = existing.get(key)
            if channel is None:
                _patch_env(root, key, None)
                state['resources'][key] = {'name': payload['name'], 'status': 'pending'}
                save_state()
                try:
                    response = client.post(base + '/channels', headers=headers, json=payload, follow_redirects=False)
                    if response.status_code in (400, 401, 403, 404, 405, 429):
                        state['resources'][key]['status'] = 'failed'
                        save_state()
                    channel = _json(response, (200, 201))
                    if not isinstance(channel, dict) or not _matches(channel, payload, guild):
                        raise ProvisionError('Kết quả tạo kênh không hợp lệ; kiểm tra Discord thủ công trước khi chạy lại.')
                except (httpx.HTTPError, ProvisionError):
                    if state['resources'][key]['status'] == 'pending':
                        state['resources'][key]['status'] = 'unknown'
                        save_state()
                    raise
            state['resources'][key] = {'name': payload['name'], 'status': 'complete', 'id': channel['id']}
            save_state()
            _patch_env(root, key, channel['id'])
            result['DISCORD_' + key] = channel['id']
        return result
    except ProvisionError:
        raise
    except (httpx.HTTPError, OSError, ValueError, TypeError, KeyError, UnicodeError):
        raise ProvisionError('Không hoàn tất thiết lập Discord local; kiểm tra kết nối/quyền và file .env, rồi chạy lại.') from None
