"""Broker: insurance and reinsurance brokerage app for Velora.

The ``engine`` package is pure Python (standard library only). It computes
premiums, splits and ledger legs without touching a database, so every rule
can be tested with plain numbers. The Velora binding lives elsewhere and only
hands the legs produced here to the VeloraERP source-adapter contract.
"""
__version__ = "0.28.0"
