"""Owner-writable ledger; agent authorization reads through a separate capability."""
import hashlib
import json
import sqlite3
from contextlib import contextmanager,nullcontext
from pathlib import Path
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey
from .authority import canonical
from .schema import Mandate, InvalidMandate, utc, stamp

DOMAIN=b'MANDATE-OS-APPROVAL-v1\x00'


def digest(payload):
    return hashlib.sha256(canonical(payload)).hexdigest()


def key_id(public):
    return hashlib.sha256(public.public_bytes_raw()).hexdigest()


def verify(envelope, trusted):
    if type(envelope) is not dict or set(envelope)!={'body','signature'}:
        raise InvalidMandate('invalid envelope')
    b=envelope['body']
    if type(b) is not dict or set(b)!={'algorithm','key_id','approved_by','approved_at','payload'}:
        raise InvalidMandate('unsupported signature metadata')
    if b['algorithm']!='Ed25519' or (b['approved_by'],b['key_id']) not in trusted:
        raise InvalidMandate('unknown owner signing key')
    public=trusted[(b['approved_by'],b['key_id'])]
    if key_id(public)!=b['key_id']:
        raise InvalidMandate('key identity mismatch')
    public.verify(bytes.fromhex(envelope['signature']),DOMAIN+canonical(b))
    m=Mandate.parse(b['payload'])
    from .schema import timestamp
    timestamp(b['approved_at'])
    if m.owner_id!=b['approved_by'] or m.payload()!=b['payload']:
        raise InvalidMandate('noncanonical or mismatched approval')
    return m


@contextmanager
def connect(path, readonly=False):
    uri=Path(path).resolve().as_uri()+('?mode=ro' if readonly else '?mode=rw')
    c=sqlite3.connect(uri,uri=True,timeout=5)
    c.row_factory=sqlite3.Row
    try:
        yield c
    finally:
        c.close()


def initialize(path):
    c=sqlite3.connect(path)
    try:
        c.executescript('''
        PRAGMA journal_mode=DELETE;
        CREATE TABLE IF NOT EXISTS mandates(
          mandate_id TEXT NOT NULL, version INTEGER NOT NULL,
          owner TEXT NOT NULL, agent TEXT NOT NULL, portfolio TEXT NOT NULL,
          envelope TEXT NOT NULL, digest TEXT NOT NULL, created_at TEXT NOT NULL,
          activated_at TEXT NOT NULL, supersedes INTEGER,
          PRIMARY KEY(mandate_id,version));
        CREATE TABLE IF NOT EXISTS lifecycle(
          sequence INTEGER PRIMARY KEY, mandate_id TEXT NOT NULL, version INTEGER NOT NULL,
          status TEXT NOT NULL CHECK(status IN ('ACTIVE','REVOKED','SUPERSEDED')),
          changed_at TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS current_scope(
          owner TEXT NOT NULL, agent TEXT NOT NULL, portfolio TEXT NOT NULL,
          mandate_id TEXT NOT NULL, version INTEGER NOT NULL,
          PRIMARY KEY(owner,agent,portfolio));
        CREATE TRIGGER IF NOT EXISTS immutable_mandate_update BEFORE UPDATE ON mandates
          BEGIN SELECT RAISE(ABORT,'immutable mandate'); END;
        CREATE TRIGGER IF NOT EXISTS immutable_mandate_delete BEFORE DELETE ON mandates
          BEGIN SELECT RAISE(ABORT,'immutable mandate'); END;
        CREATE TRIGGER IF NOT EXISTS immutable_lifecycle_update BEFORE UPDATE ON lifecycle
          BEGIN SELECT RAISE(ABORT,'append only lifecycle'); END;
        CREATE TRIGGER IF NOT EXISTS immutable_lifecycle_delete BEFORE DELETE ON lifecycle
          BEGIN SELECT RAISE(ABORT,'append only lifecycle'); END;
        ''')
    finally:
        c.close()


class OwnerAuthority:
    """Owner-only process. Never supply this capability or its key to the agent."""
    def __init__(self,path,private_key,owner_id,clock):
        self.path,self.key,self.owner,self.clock=path,private_key,owner_id,clock

    def _transaction_event(self,c,mid,version,portfolio,status,now):
        # Optional M3 ordering record, atomically committed with the owner change.
        if c.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='transaction_events'").fetchone():
            row=c.execute('SELECT state_json FROM financial_portfolios WHERE portfolio_id=?',(portfolio,)).fetchone()
            state_version=json.loads(row['state_json'])['version'] if row else 0
            c.execute('INSERT INTO transaction_events(intent_id,portfolio_id,kind,state_version,event_time,data) VALUES(NULL,?,?,?,?,?)',
                      (portfolio,'MANDATE_'+status,state_version,stamp(now),canonical({'mandate_id':mid,'version':version}).decode()))
            from . import vault
            artifact=c.execute('SELECT envelope FROM mandates WHERE mandate_id=? AND version=?',(mid,version)).fetchone()
            vault.append(c,portfolio,'MANDATE_EVENT',{'mandate_id':mid,'version':version,'status':status,
                         'approval':json.loads(artifact['envelope'])},now)

    def approve(self,draft,confirm):
        m=Mandate.parse(draft)
        if m.owner_id!=self.owner:
            raise InvalidMandate('owner mismatch')
        p=m.payload(); d=digest(p)
        # Callback must display this exact canonical payload and obtain local owner input.
        if confirm(canonical(p).decode(),d) != 'APPROVE '+d:
            raise InvalidMandate('explicit owner approval required')
        now=utc(self.clock)
        if now>=m.expires_at:
            raise InvalidMandate('cannot approve expired mandate')
        public=self.key.public_key()
        b={'algorithm':'Ed25519','key_id':key_id(public),'approved_by':self.owner,
           'approved_at':stamp(now),'payload':p}
        envelope={'body':b,'signature':self.key.sign(DOMAIN+canonical(b)).hex()}
        with connect(self.path) as c:
            try:
                c.execute('BEGIN IMMEDIATE')
                old=c.execute('SELECT * FROM current_scope WHERE owner=? AND agent=? AND portfolio=?',
                              (m.owner_id,m.agent_id,m.portfolio_id)).fetchone()
                if old:
                    if old['mandate_id']!=m.mandate_id or m.version!=old['version']+1:
                        raise InvalidMandate('amendments must increment same scope mandate by one')
                elif m.version!=1:
                    raise InvalidMandate('initial version must be one')
                prior=c.execute('SELECT owner,agent,portfolio FROM mandates WHERE mandate_id=? LIMIT 1',
                                (m.mandate_id,)).fetchone()
                if prior and tuple(prior)!=(m.owner_id,m.agent_id,m.portfolio_id):
                    raise InvalidMandate('mandate identity scope is immutable')
                if old:
                    previous=c.execute('SELECT envelope FROM mandates WHERE mandate_id=? AND version=?',
                                       (old['mandate_id'],old['version'])).fetchone()
                    verify(json.loads(previous['envelope']),{(self.owner,key_id(public)):public})
                c.execute('INSERT INTO mandates VALUES(?,?,?,?,?,?,?,?,?,?)',
                          (m.mandate_id,m.version,m.owner_id,m.agent_id,m.portfolio_id,
                           canonical(envelope).decode(),d,stamp(now),stamp(now),old['version'] if old else None))
                if old:
                    c.execute('INSERT INTO lifecycle(mandate_id,version,status,changed_at) VALUES(?,?,?,?)',
                              (old['mandate_id'],old['version'],'SUPERSEDED',stamp(now)))
                    self._transaction_event(c,old['mandate_id'],old['version'],m.portfolio_id,'SUPERSEDED',now)
                c.execute('INSERT INTO lifecycle(mandate_id,version,status,changed_at) VALUES(?,?,?,?)',
                          (m.mandate_id,m.version,'ACTIVE',stamp(now)))
                c.execute('INSERT OR REPLACE INTO current_scope VALUES(?,?,?,?,?)',
                          (m.owner_id,m.agent_id,m.portfolio_id,m.mandate_id,m.version))
                self._transaction_event(c,m.mandate_id,m.version,m.portfolio_id,'ACTIVE',now)
                c.commit()
            except BaseException:
                c.rollback(); raise
        return envelope

    def revoke(self,mandate_id,version):
        with connect(self.path) as c:
            try:
                c.execute('BEGIN IMMEDIATE')
                row=c.execute('SELECT owner,envelope,portfolio FROM mandates WHERE mandate_id=? AND version=?',
                              (mandate_id,version)).fetchone()
                if not row or row['owner']!=self.owner:
                    raise InvalidMandate('unknown mandate or wrong owner')
                public=self.key.public_key()
                verify(json.loads(row['envelope']),{(self.owner,key_id(public)):public})
                status=c.execute('SELECT status FROM lifecycle WHERE mandate_id=? AND version=? ORDER BY sequence DESC LIMIT 1',
                                 (mandate_id,version)).fetchone()
                if not status or status['status']!='ACTIVE':
                    raise InvalidMandate('only active lifecycle can be revoked')
                c.execute('INSERT INTO lifecycle(mandate_id,version,status,changed_at) VALUES(?,?,?,?)',
                          (mandate_id,version,'REVOKED',stamp(utc(self.clock))))
                self._transaction_event(c,mandate_id,version,row['portfolio'],'REVOKED',utc(self.clock))
                c.commit()
            except BaseException:
                c.rollback(); raise


class AuthorityReader:
    """Read-only agent-side authorization capability. Trusted keys are supplied out of band."""
    def __init__(self,path,trusted,clock):
        self.path,self.trusted,self.clock=path,dict(trusted),clock

    def check(self,mandate_id,version,owner,agent,portfolio,connection=None):
        try:
            with (nullcontext(connection) if connection is not None else connect(self.path,True)) as c:
                if connection is None:c.execute('BEGIN')
                row=c.execute('SELECT * FROM mandates WHERE mandate_id=? AND version=?',(mandate_id,version)).fetchone()
                if not row:
                    return 'MANDATE_UNKNOWN',None
                e=json.loads(row['envelope']); m=verify(e,self.trusted)
                if (m.mandate_id,m.version,m.owner_id,m.agent_id,m.portfolio_id)!=(row['mandate_id'],row['version'],row['owner'],row['agent'],row['portfolio']) or digest(m.payload())!=row['digest']:
                    return 'MANDATE_INTEGRITY',None
                if (owner,agent,portfolio)!=(m.owner_id,m.agent_id,m.portfolio_id):
                    return 'MANDATE_SCOPE',None
                event=c.execute('SELECT status FROM lifecycle WHERE mandate_id=? AND version=? ORDER BY sequence DESC LIMIT 1',
                                (mandate_id,version)).fetchone()
                if not event or event['status'] not in ('ACTIVE','REVOKED','SUPERSEDED'):
                    return 'MANDATE_INVALID_STATE',None
                if event['status']!='ACTIVE':
                    return 'MANDATE_'+event['status'],None
                latest=c.execute('SELECT mandate_id,version FROM current_scope WHERE owner=? AND agent=? AND portfolio=?',
                                 (owner,agent,portfolio)).fetchone()
                if not latest or tuple(latest)!=(mandate_id,version):
                    return 'MANDATE_SUPERSEDED',None
                now=utc(self.clock)
                if now<m.effective_at:
                    return 'MANDATE_NOT_EFFECTIVE',None
                if now>=m.expires_at:
                    return 'MANDATE_EXPIRED',None
                return 'ACTIVE',m
        except Exception:
            # Includes database, signature, schema, clock and corrupt encoding errors.
            return 'MANDATE_INVALID',None
