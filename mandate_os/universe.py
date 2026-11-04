"""Closed synthetic common-equity registry; no real market data."""
REGISTRY={'COMPANY-A':'ISSUER-A','COMPANY-A-ALT':'ISSUER-A'}
REGISTRY.update({f'EQUITY-{i:02}':f'ISSUER-{i:02}' for i in range(1,49)})
