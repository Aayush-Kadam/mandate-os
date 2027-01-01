"""Atomic evidence append/export. Checkpoint signer is never an agent capability."""
from datetime import datetime,timezone
from dataclasses import asdict,is_dataclass
import json
import sqlite3
import uuid
from pathlib import Path
from evidence_format import wire,canonical,digest,record_hash

CHECKPOINT_DOMAIN=b'MANDATE-OS-CHECKPOINT-v1\x00'


def initialize(c):
    c.executescript('''
    CREATE TABLE IF NOT EXISTS evidence_streams(portfolio TEXT PRIMARY KEY,stream_id TEXT UNIQUE NOT NULL);
    CREATE TABLE IF NOT EXISTS evidence_records(portfolio TEXT NOT NULL,sequence INTEGER NOT NULL,
      body TEXT NOT NULL,previous_hash TEXT NOT NULL,record_hash TEXT NOT NULL,PRIMARY KEY(portfolio,sequence));
    CREATE TRIGGER IF NOT EXISTS evidence_no_update BEFORE UPDATE ON evidence_records
      BEGIN SELECT RAISE(ABORT,'immutable audit record'); END;
    CREATE TRIGGER IF NOT EXISTS evidence_no_delete BEFORE DELETE ON evidence_records
      BEGIN SELECT RAISE(ABORT,'append only audit record'); END;
    ''')


def append(c,portfolio,kind,data,when,*,schema_version=1):
    if type(schema_version) is not int or not (schema_version==1 or schema_version==2 and kind=='DECISION'):
        raise ValueError('unsupported evidence record version')
    if not c.execute("SELECT 1 FROM sqlite_master WHERE name='evidence_records'").fetchone():return
    row=c.execute('SELECT stream_id FROM evidence_streams WHERE portfolio=?',(portfolio,)).fetchone()
    if not row:
        stream=uuid.uuid4().hex;c.execute('INSERT INTO evidence_streams VALUES(?,?)',(portfolio,stream))
    else:stream=row[0]
    last=c.execute('SELECT sequence,record_hash FROM evidence_records WHERE portfolio=? ORDER BY sequence DESC LIMIT 1',(portfolio,)).fetchone()
    sequence=last[0]+1 if last else 1;previous=last[1] if last else '0'*64
    body={'schema_version':schema_version,'stream_id':stream,'portfolio_id':portfolio,'sequence':sequence,
          'kind':kind,'time':wire(when),'data':wire(data)}
    hashed=record_hash(body,previous)
    c.execute('INSERT INTO evidence_records VALUES(?,?,?,?,?)',(portfolio,sequence,canonical(body).decode(),previous,hashed))


def view(c,portfolio):
    row=c.execute('SELECT * FROM financial_portfolios WHERE portfolio_id=?',(portfolio,)).fetchone()
    if row is None:return None
    # SQL row column order is defined by the v1 financial table, no private fields.
    state=json.loads(row[1]);market=json.loads(row[2]);policy=json.loads(row[3])
    from decimal import Decimal
    state['cash']['total']=wire(Decimal(state['cash']['total']));state['spent']=[[k,wire(Decimal(v))] for k,v in state['spent']]
    state['valuation_timestamp']=wire(datetime.fromisoformat(state['valuation_timestamp']))
    market['timestamp']=wire(datetime.fromisoformat(market['timestamp']))
    for q in market['prices']:q['price']=wire(Decimal(q['price']));q['timestamp']=wire(datetime.fromisoformat(q['timestamp']))
    for k in ('fixed_fee','fee_rate','slippage'):policy[k]=wire(Decimal(policy[k]))
    return {'state':state,'market':market,'policy':policy,'fees_total':wire(Decimal(row[4])),
            'reservations':[dict(r) for r in c.execute('SELECT * FROM reservations WHERE portfolio_id=? ORDER BY intent_id',(portfolio,))],
            'transactions':[dict(r) for r in c.execute('SELECT * FROM transactions WHERE portfolio_id=? ORDER BY intent_id',(portfolio,))]}


def raw(value):
    if is_dataclass(value):return raw(asdict(value))
    if type(value) is dict:return {str(k):raw(v) for k,v in value.items()}
    if type(value) in (list,tuple):return [raw(v) for v in value]
    if value is None or type(value) in (str,int,bool):return value
    return {'unsupported_python_type':type(value).__name__,'representation':repr(value)[:512]}


def export_bundle(path,portfolio,audit_key,bundle_path,checkpoint_path,checkpoint_clock=None):
    """Trusted auditor operation; caller retains checkpoint separately from bundle."""
    c=sqlite3.connect(path,isolation_level=None);c.row_factory=sqlite3.Row
    try:
        c.execute('BEGIN IMMEDIATE')
        current=view(c,portfolio)
        last=c.execute('SELECT body FROM evidence_records WHERE portfolio=? ORDER BY sequence DESC LIMIT 1',(portfolio,)).fetchone()
        prior=json.loads(last[0]) if last else None
        if prior is None or prior['kind']!='SNAPSHOT' or canonical(prior['data'])!=canonical(current):
            append(c,portfolio,'SNAPSHOT',current,datetime.now(timezone.utc))
        rows=c.execute('SELECT * FROM evidence_records WHERE portfolio=? ORDER BY sequence',(portfolio,)).fetchall()
        stream=c.execute('SELECT stream_id FROM evidence_streams WHERE portfolio=?',(portfolio,)).fetchone()[0]
        c.commit()
    except BaseException:c.rollback();raise
    finally:c.close()
    records=[{'body':json.loads(r['body']),'previous_hash':r['previous_hash'],'hash':r['record_hash']} for r in rows]
    public=audit_key.public_key().public_bytes_raw();import hashlib
    body={'schema_version':1,'algorithm':'Ed25519','key_id':hashlib.sha256(public).hexdigest(),
          'stream_id':stream,'portfolio_id':portfolio,'sequence':len(records),'head_hash':records[-1]['hash'],
          'created_at':wire(checkpoint_clock() if checkpoint_clock else datetime.now(timezone.utc))}
    checkpoint={'body':body,'signature':audit_key.sign(CHECKPOINT_DOMAIN+canonical(body)).hex()}
    bundle={'schema_version':1,'stream_id':stream,'portfolio_id':portfolio,'records':records,'checkpoint':checkpoint}
    Path(bundle_path).parent.mkdir(parents=True,exist_ok=True);Path(checkpoint_path).parent.mkdir(parents=True,exist_ok=True)
    Path(bundle_path).write_bytes(canonical(bundle));Path(checkpoint_path).write_bytes(canonical(checkpoint))
    return bundle,checkpoint
