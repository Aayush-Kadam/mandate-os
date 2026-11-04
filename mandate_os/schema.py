"""Strict v1 schema for the frozen Gate 0 supported universe."""
from dataclasses import dataclass
from datetime import datetime, timezone
from decimal import Decimal
import re
from .universe import REGISTRY


class InvalidMandate(ValueError):
    pass


def timestamp(value):
    if type(value) is not str or not re.fullmatch(r'\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ', value):
        raise InvalidMandate('UTC whole-second timestamp required')
    try:
        return datetime.strptime(value, '%Y-%m-%dT%H:%M:%SZ').replace(tzinfo=timezone.utc)
    except ValueError as e:
        raise InvalidMandate('invalid timestamp') from e


def utc(clock):
    value = clock()
    if not isinstance(value, datetime) or value.tzinfo is None or value.utcoffset() is None:
        raise InvalidMandate('trusted clock must be timezone aware')
    return value.astimezone(timezone.utc)


def stamp(value):
    return value.astimezone(timezone.utc).strftime('%Y-%m-%dT%H:%M:%SZ')


FIELDS = {'schema_version','mandate_id','version','owner_id','agent_id','portfolio_id',
          'currency','actions','instruments','issuers','venues','max_concentration',
          'max_order_usd','minimum_cash_usd','allow_leverage','allow_short_selling',
          'effective_at','expires_at'}


@dataclass(frozen=True)
class Mandate:
    mandate_id: str
    version: int
    owner_id: str
    agent_id: str
    portfolio_id: str
    actions: tuple[str, ...]
    instruments: tuple[str, ...]
    issuers: tuple[str, ...]
    venues: tuple[str, ...]
    max_concentration: Decimal
    max_order_usd: Decimal
    minimum_cash_usd: Decimal
    effective_at: datetime
    expires_at: datetime
    schema_version: int = 1
    max_cumulative_usd: Decimal | None = None
    allow_risk_reducing: bool = False
    asset_classes: tuple[str, ...] = ('US_EQUITIES',)

    @classmethod
    def parse(cls, p):
        extra={'max_cumulative_usd','allow_risk_reducing','asset_classes'}
        if type(p) is not dict or set(p) != (FIELDS | extra if p.get('schema_version')==2 else FIELDS):
            raise InvalidMandate('missing or unknown fields')
        if type(p['schema_version']) is not int or p['schema_version'] not in (1,2):
            raise InvalidMandate('unsupported schema')
        if type(p['version']) is not int or not 1 <= p['version'] <= 2147483647:
            raise InvalidMandate('invalid version')
        for key in ('mandate_id','owner_id','agent_id','portfolio_id'):
            if type(p[key]) is not str or not re.fullmatch('[A-Z][A-Z0-9-]{0,63}',p[key]):
                raise InvalidMandate('invalid identity')
        v2=p['schema_version']==2
        for key, supported in [('actions',{'BUY','SELL'}),('instruments',set(REGISTRY) if v2 else {'COMPANY-A'}),
                               ('issuers',set(REGISTRY.values()) if v2 else {'ISSUER-A'}),('venues',{'SIM-A'})]:
            a=p[key]
            if type(a) is not list or not a or any(type(x) is not str for x in a):
                raise InvalidMandate('invalid scope')
            if len(a)!=len(set(a)) or not set(a)<=supported:
                raise InvalidMandate('unsupported or duplicate scope')
        if p['currency']!='USD' or type(p['currency']) is not str:
            raise InvalidMandate('unsupported currency')
        if p['allow_leverage'] is not False or p['allow_short_selling'] is not False:
            raise InvalidMandate('unsupported borrowing or short authority')
        ds={}
        for key, precision in [('max_concentration',6),('max_order_usd',2),('minimum_cash_usd',2)]:
            v=p[key]
            if type(v) is not str or not re.fullmatch(r'(0|[1-9]\d{0,11})(\.\d{1,'+str(precision)+'})?',v):
                raise InvalidMandate('invalid exact decimal')
            ds[key]=Decimal(v)
        if not Decimal('0')<ds['max_concentration']<=Decimal('1') or ds['max_order_usd']<=0:
            raise InvalidMandate('invalid financial limits')
        effective, expires = timestamp(p['effective_at']),timestamp(p['expires_at'])
        if effective>=expires:
            raise InvalidMandate('invalid validity interval')
        cumulative=None
        if v2:
            if type(p['allow_risk_reducing']) is not bool or p['asset_classes']!=['US_EQUITIES']:
                raise InvalidMandate('unsupported risk exception or asset class')
            if any(REGISTRY[i] not in p['issuers'] for i in p['instruments']):
                raise InvalidMandate('instrument issuer not permitted')
            value=p['max_cumulative_usd']
            if type(value) is not str or not re.fullmatch(r'(0|[1-9]\d{0,11})(\.\d{1,2})?',value) or Decimal(value)<=0:
                raise InvalidMandate('invalid cumulative limit')
            cumulative=Decimal(value)
        return cls(*(p[k] for k in ('mandate_id','version','owner_id','agent_id','portfolio_id')),
                   *(tuple(sorted(p[k])) for k in ('actions','instruments','issuers','venues')),
                   **ds,effective_at=effective,expires_at=expires,schema_version=p['schema_version'],
                   max_cumulative_usd=cumulative,allow_risk_reducing=p['allow_risk_reducing'] if v2 else False)

    def payload(self):
        p = {'schema_version':self.schema_version,'mandate_id':self.mandate_id,'version':self.version,
                'owner_id':self.owner_id,'agent_id':self.agent_id,'portfolio_id':self.portfolio_id,
                'currency':'USD','actions':list(self.actions),'instruments':list(self.instruments),
                'issuers':list(self.issuers),'venues':list(self.venues),
                'max_concentration':format(self.max_concentration,'.6f'),
                'max_order_usd':format(self.max_order_usd,'.2f'),
                'minimum_cash_usd':format(self.minimum_cash_usd,'.2f'),
                'allow_leverage':False,'allow_short_selling':False,
                'effective_at':stamp(self.effective_at),'expires_at':stamp(self.expires_at)}
        if self.schema_version==2:
            p.update(max_cumulative_usd=format(self.max_cumulative_usd,'.2f'),
                     allow_risk_reducing=self.allow_risk_reducing,asset_classes=list(self.asset_classes))
        return p
