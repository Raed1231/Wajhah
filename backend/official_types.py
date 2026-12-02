"""The complaint types each covered service lists on the authority's own form (backend/authority_maps/<service>.json),
read by the Wajhah team on the official site. They are the authority's own definition of what that form takes, so a
complaint whose subject clearly is one of them is routing evidence for that service (each type has an evidence id).

Structure only, written by the team. Loaded once; a malformed map fails loudly at start-up rather than routing wrong."""
import json
from pathlib import Path
import re

MAPS_DIR = Path(__file__).with_name('authority_maps')
_SERVICE_ID = re.compile(r'^svc\.[a-z0-9_.]{3,80}$')


def load(maps_dir=MAPS_DIR):
    """{type_id: {'service_id', 'group', 'name', 'mapped_at'}} in the form's own order. Ids are 'otype.<service>.<n>'."""
    types = {}
    for path in sorted(maps_dir.glob('svc.*.json')):
        data = json.loads(path.read_text(encoding='utf-8'))
        service_id = data.get('service_id')
        if service_id != path.stem or not _SERVICE_ID.match(service_id):
            raise ValueError(f'{path.name}: service_id does not match the file name')
        groups = (data.get('types') or {}).get('groups') or []
        number = 0
        for group in groups:
            name = group.get('name')
            items = group.get('items')
            if not isinstance(name, str) or not name.strip() or not isinstance(items, list):
                raise ValueError(f'{path.name}: a type group without a name or items')
            details = group.get('details') or {}
            if not isinstance(details, dict):
                raise ValueError(f'{path.name}: type details must map a type to its description')
            for item in items:
                if not isinstance(item, str) or not item.strip():
                    raise ValueError(f'{path.name}: an empty complaint type')
                number += 1
                about = details.get(item)
                types[f'otype.{service_id}.{number:03d}'] = {
                    'service_id': service_id, 'group': name.strip(), 'name': item.strip(),
                    # The authority's own description of the type, shown on its form (when it has one).
                    'about': ' '.join(about.split())[:400] if isinstance(about, str) and about.strip() else '',
                    'mapped_at': data.get('mapped_at') or '',
                }
    return types


def scopes(maps_dir=MAPS_DIR):
    """{service_id: the authority's own statement of what the channel takes, read on its official site}."""
    found = {}
    for path in sorted(maps_dir.glob('svc.*.json')):
        data = json.loads(path.read_text(encoding='utf-8'))
        scope = data.get('official_scope')
        if isinstance(scope, str) and scope.strip():
            found[data['service_id']] = ' '.join(scope.split())[:800]
    return found


def for_prompt(types, service_ids, official_scopes=None):
    """The model's view: per service, the official scope statement and its form's groups (type id, name, description)."""
    official_scopes = official_scopes or {}
    out = []
    for service_id in service_ids:
        groups = {}
        for type_id, item in types.items():
            if item['service_id'] == service_id:
                entry = {'id': type_id, 'name': item['name']}
                if item['about']:
                    entry['about'] = item['about']
                groups.setdefault(item['group'], []).append(entry)
        if groups:
            mapped = next(item['mapped_at'] for item in types.values() if item['service_id'] == service_id)
            entry = {'service_id': service_id, 'read_on_official_form': mapped}
            if service_id in official_scopes:
                entry['official_scope'] = official_scopes[service_id]
            entry['groups'] = [{'name': name, 'types': items} for name, items in groups.items()]
            out.append(entry)
    return out
