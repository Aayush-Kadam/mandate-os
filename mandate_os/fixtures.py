from datetime import datetime,timezone
from decimal import Decimal as D
from .risk import Portfolio,PortfolioState,CashBalance,Position,MarketPrice,MarketSnapshot
from .universe import REGISTRY

NOW=datetime(2026,11,4,12,tzinfo=timezone.utc)


def million(timestamp=NOW,cash=D('100000'),company_a=400,version=0):
    positions=(Position('COMPANY-A','ISSUER-A',company_a),)+tuple(Position(f'EQUITY-{i:02}',f'ISSUER-{i:02}',200) for i in range(1,44))
    state=PortfolioState(Portfolio('PORT','OWNER'),CashBalance(cash),positions,(),(),version,timestamp)
    snapshot=MarketSnapshot('SIM-SNAPSHOT',timestamp,tuple(MarketPrice(i,D('100'),timestamp) for i in REGISTRY))
    return state,snapshot


def draft_v2():
    return dict(schema_version=2,mandate_id='MND-002',version=1,owner_id='OWNER',agent_id='AGENT',
                portfolio_id='PORT',currency='USD',actions=['BUY','SELL'],instruments=sorted(REGISTRY),
                issuers=sorted(set(REGISTRY.values())),venues=['SIM-A'],max_concentration='0.05',
                max_order_usd='35000.00',minimum_cash_usd='50000.00',allow_leverage=False,allow_short_selling=False,
                effective_at='2026-11-04T12:00:00Z',expires_at='2026-12-01T00:00:00Z',
                max_cumulative_usd='100000.00',allow_risk_reducing=False,asset_classes=['US_EQUITIES'])
