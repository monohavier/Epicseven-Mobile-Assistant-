"""Append-only transaction journal. A pending record reaches disk before the tap that spends currency."""
import json
import os
import uuid
from datetime import datetime, timezone
from enum import Enum
from pathlib import Path
from typing import Optional


class TxStatus(str, Enum):
    PENDING = 'pending'
    CONFIRMED = 'confirmed'
    REJECTED = 'rejected'
    UNCERTAIN = 'uncertain'


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec='milliseconds')


class Journal:
    """한 줄에 JSON 기록 하나. 쓸 때마다 fsync한다. 깨진 줄은 읽을 때 무시한다."""

    MAX_BYTES = 5 * 1024 * 1024

    def __init__(self, path):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._seq = len(self.read())

    def append(self, record: dict) -> None:
        if self.path.exists() and self.path.stat().st_size >= self.MAX_BYTES:
            self.path.replace(self.path.with_name(f'{self.path.stem}.1{self.path.suffix}'))
        self._seq += 1
        line = dict(record, seq=self._seq)
        with self.path.open('a', encoding='utf-8') as handle:
            handle.write(json.dumps(line, ensure_ascii=False) + '\n')
            handle.flush()
            os.fsync(handle.fileno())

    def read(self) -> list:
        if not self.path.exists():
            return []
        records = []
        for line in self.path.read_text(encoding='utf-8').splitlines():
            try:
                record = json.loads(line)
            except ValueError:
                continue
            if isinstance(record, dict):
                records.append(record)
        return records

    def _transactions(self) -> dict:
        """거래별로, 열릴 때의 필드와 마지막 상태를 합한 기록."""
        transactions = {}
        for record in self.read():
            tx = record.get('tx')
            if tx:
                transactions.setdefault(tx, {}).update(record)
        return transactions

    def start_session(self, session: str, settings: dict) -> int:
        """세션 시작을 기록하고 이전 세션에서 끝내지 못한 거래를 uncertain로 처리한다. 처리한 건수."""
        self.append({'ts': _now(), 'session': session, 'kind': 'session', 'event': 'start', 'settings': settings})
        stale = [tx for tx, record in self._transactions().items()
                 if record['status'] == TxStatus.PENDING.value and record.get('session') != session]
        for tx in stale:
            self.append({'ts': _now(), 'tx': tx, 'status': TxStatus.UNCERTAIN.value, 'detail': '이전 세션 미완료'})
        return len(stale)

    def open_transaction(self, session: str, kind: str, item: Optional[str], frame: int,
                         cost_gold: int, cost_skystones: int, detail: str = '') -> str:
        """`detail` says what a spend outside gold and Skystones cost (the exploration shop's fragments)."""
        tx = uuid.uuid4().hex[:12]
        self.append({'ts': _now(), 'session': session, 'tx': tx, 'kind': kind, 'item': item, 'frame': frame,
                     'cost_gold': cost_gold, 'cost_skystones': cost_skystones, 'detail': detail,
                     'status': TxStatus.PENDING.value})
        return tx

    def close_transaction(self, tx: str, status: TxStatus) -> None:
        self.append({'ts': _now(), 'tx': tx, 'status': status.value})

    def finish_session(self, session: str, result: dict) -> None:
        self.append({'ts': _now(), 'session': session, 'kind': 'session', 'event': 'finish', 'result': result})

    def count(self, session: str, kind: str, status: TxStatus) -> int:
        return sum(1 for record in self._transactions().values()
                   if record.get('kind') == kind and record.get('session') == session
                   and record['status'] == status.value)
