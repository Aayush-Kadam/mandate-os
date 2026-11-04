"""Shared wire/canonical primitives only; no financial or authority decisions."""
from dataclasses import is_dataclass,asdict
from datetime import datetime,timezone
from decimal import Decimal
import hashlib
import json
import unicodedata


def decimal_text(x):
    if not x.is_finite():raise ValueError('nonfinite decimal')
    s=format(x,'f')
    if '.' in s:s=s.rstrip('0').rstrip('.')
    return '0' if x==0 else s


def wire(x):
    if is_dataclass(x):return wire(asdict(x))
    if type(x) is Decimal:return decimal_text(x)
    if isinstance(x,datetime):
        if x.tzinfo is None:raise ValueError('naive time')
        return x.astimezone(timezone.utc).isoformat().replace('+00:00','Z')
    if type(x) in (list,tuple):return [wire(v) for v in x]
    if type(x) is dict:
        if any(type(k) is not str for k in x):raise ValueError('string keys only')
        return {k:wire(v) for k,v in x.items()}
    if x is None or type(x) in (str,int,bool):return x
    raise ValueError('unsupported wire value')


def canonical(x):
    def check(v):
        if v is None or type(v) in (bool,int):return
        if type(v) is str:
            if unicodedata.normalize('NFC',v)!=v:raise ValueError('non-NFC string')
            v.encode('utf-8');return
        if type(v) is list:
            for a in v:check(a)
            return
        if type(v) is dict:
            for k,a in v.items():
                if type(k) is not str:raise ValueError('key type')
                check(k);check(a)
            return
        raise ValueError('floats/unsupported canonical values forbidden')
    check(x)
    return json.dumps(x,sort_keys=True,separators=(',',':'),ensure_ascii=True,allow_nan=False).encode('ascii')


def loads(text):
    def unique(items):
        d={}
        for k,v in items:
            if k in d:raise ValueError('duplicate JSON key')
            d[k]=v
        return d
    def bad(value):raise ValueError('JSON float/nonfinite unsupported')
    x=json.loads(text,object_pairs_hook=unique,parse_float=bad,parse_constant=bad);canonical(x);return x


def digest(x):return hashlib.sha256(canonical(x)).hexdigest()


def record_hash(body,previous):
    data=canonical(body)
    return hashlib.sha256(b'MANDATE-OS-AUDIT-v1\x00'+bytes.fromhex(previous)+len(data).to_bytes(8,'big')+data).hexdigest()
