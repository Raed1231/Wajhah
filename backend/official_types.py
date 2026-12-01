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
            for item in items:
                if not isinstance(item, str) or not item.strip():
                    raise ValueError(f'{path.name}: an empty complaint type')
                number += 1
                types[f'otype.{service_id}.{number:03d}'] = {
                    'service_id': service_id, 'group': name.strip(), 'name': item.strip(),
                    'mapped_at': data.get('mapped_at') or '',
                }
    return types


def for_prompt(types, service_ids):
    """The model's view: per service, its groups with each type's id and name (nothing else)."""
    out = []
    for service_id in service_ids:
        groups = {}
        for type_id, item in types.items():
            if item['service_id'] == service_id:
                groups.setdefault(item['group'], []).append({'id': type_id, 'name': item['name']})
        if groups:
            mapped = next(item['mapped_at'] for item in types.values() if item['service_id'] == service_id)
            out.append({'service_id': service_id, 'read_on_official_form': mapped,
                        'groups': [{'name': name, 'types': items} for name, items in groups.items()]})
    return out
