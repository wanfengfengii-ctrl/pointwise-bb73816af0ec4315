import json
import os
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path

from wire import Problem


@dataclass(frozen=True)
class RecoveryBatch:
    batch: str
    proof_id: int
    load_id: int
    order: tuple[int, ...]
    marks: tuple[str, ...]
    origins: tuple[str, ...]
    base_sequence: int
    backup_path: str
    restored: bool
    recovered: bool
    intended: tuple[str, ...]
    confirmed: tuple[dict, ...]


class RecoveryLedger:
    """试印批台账。印台库可被备份替换，台账始终独立保留。"""

    def __init__(self, path):
        self.path = Path(path)
        self.lock_path = self.path.with_suffix('.lock')

    def _read(self):
        if not self.path.exists():
            return {'batches': {}}
        with self.path.open(encoding='utf-8') as stream:
            data = json.load(stream)
        data.setdefault('batches', {})
        return data

    def _write(self, data):
        temporary = self.path.with_name(self.path.name + '.tmp')
        with temporary.open('w', encoding='utf-8') as stream:
            json.dump(data, stream, ensure_ascii=False, sort_keys=True)
        os.replace(temporary, self.path)

    @contextmanager
    def update(self):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        handle = open(self.lock_path, 'a+')
        try:
            import fcntl
            fcntl.flock(handle.fileno(), fcntl.LOCK_EX)
            data = self._read()
            yield data
            self._write(data)
        finally:
            handle.close()

    def view(self):
        with self.update() as data:
            return data

    def get(self, batch):
        entry = self.view()['batches'].get(batch)
        return None if entry is None else self._to_batch(entry)

    def require(self, batch):
        entry = self.get(batch)
        if entry is None:
            raise Problem('recovery_batch_not_found', 404)
        return entry

    def active_batch(self):
        for entry in self.view()['batches'].values():
            if not entry['recovered']:
                return self._to_batch(entry)
        return None

    def create(self, batch, proof_id, load_id, order, marks, origins, base_sequence, backup_path):
        with self.update() as data:
            if batch in data['batches']:
                raise Problem('recovery_batch_exists', 409)
            if any(not item['recovered'] for item in data['batches'].values()):
                raise Problem('recovery_batch_active', 409)
            data['batches'][batch] = {
                'batch': batch,
                'proof_id': proof_id,
                'load_id': load_id,
                'order': list(order),
                'marks': list(marks),
                'origins': list(origins),
                'base_sequence': base_sequence,
                'backup_path': str(backup_path),
                'restored': False,
                'recovered': False,
                'intended': [],
                'confirmed': [],
            }
        return self.require(batch)

    def mark_restored(self, batch):
        with self.update() as data:
            entry = self._entry(data, batch)
            entry['restored'] = True

    def mark_recovered(self, batch):
        with self.update() as data:
            entry = self._entry(data, batch)
            entry['restored'] = True
            entry['recovered'] = True

    def note_intended(self, batch, request):
        with self.update() as data:
            entry = self._entry(data, batch)
            if request not in entry['intended']:
                entry['intended'].append(request)

    def note_confirmed(self, batch, record):
        with self.update() as data:
            entry = self._entry(data, batch)
            if not any(item['request'] == record['request'] for item in entry['confirmed']):
                entry['confirmed'].append(record)

    def retain_outstanding(self, batch, requests):
        """接回后只保留仍待续印的受理原号，已核实项移出受理名单。"""
        with self.update() as data:
            entry = self._entry(data, batch)
            entry['intended'] = [name for name in entry['intended'] if name in set(requests)]

    def resolve_intended(self, batch, request):
        """原号已实压成立，移出受理名单。"""
        with self.update() as data:
            entry = self._entry(data, batch)
            entry['intended'] = [name for name in entry['intended'] if name != request]

    def _entry(self, data, batch):
        entry = data['batches'].get(batch)
        if entry is None:
            raise Problem('recovery_batch_not_found', 404)
        return entry

    def _to_batch(self, entry):
        return RecoveryBatch(
            entry['batch'], entry['proof_id'], entry['load_id'],
            tuple(entry['order']), tuple(entry['marks']), tuple(entry['origins']),
            entry['base_sequence'], entry['backup_path'], entry['restored'], entry['recovered'],
            tuple(entry['intended']), tuple(dict(item) for item in entry['confirmed']),
        )


def device_token(proof_id, batch, request):
    """试印原号到不透明设备令牌的确定性映射，接回后可重算。"""
    return f'recovery:{proof_id}:{batch}:{request}'
