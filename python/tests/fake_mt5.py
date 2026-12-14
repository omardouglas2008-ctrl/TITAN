"""A minimal fake of the MetaTrader5 package for tests (field names match the real API)."""
from types import SimpleNamespace


class FakeMT5:
    def __init__(self, margin_mode=2, server="FTMO-Demo", login=123456, symbols=("XAUUSD",),
                 init_ok=True, tick_time_msc=1_765_620_000_000, trade_mode=4):
        self.margin_mode, self.server, self.login = margin_mode, server, login
        self.symbols, self.init_ok, self.tick_time_msc = symbols, init_ok, tick_time_msc
        self.trade_mode = trade_mode
        self.order_send_calls = 0

    def initialize(self, *a, **k): return self.init_ok
    def shutdown(self): pass
    def last_error(self): return (1, "fake")
    def terminal_info(self): return SimpleNamespace(connected=True, trade_allowed=True)

    def account_info(self):
        return SimpleNamespace(login=self.login, server=self.server, company="FTMO S.R.O.",
                               currency="USD", margin_mode=self.margin_mode, leverage=30,
                               balance=100000.0, equity=99950.0, trade_allowed=True,
                               trade_expert=True)

    def symbol_info(self, name):
        if name not in self.symbols:
            return None
        return SimpleNamespace(name=name, digits=2, point=0.01, trade_tick_size=0.01,
                               trade_tick_value=1.0, trade_tick_value_loss=1.0,
                               trade_contract_size=100.0, volume_min=0.01, volume_step=0.01,
                               volume_max=50.0, trade_stops_level=0, trade_freeze_level=0,
                               trade_mode=self.trade_mode, filling_mode=2, currency_profit="USD")

    def symbols_get(self, pattern):
        return [SimpleNamespace(name=s) for s in self.symbols]

    def symbol_select(self, name, enable): return name in self.symbols

    def symbol_info_tick(self, name):
        return SimpleNamespace(time_msc=self.tick_time_msc, bid=2650.10, ask=2650.35)

    def order_send(self, *a, **k):  # must never be called in Phase 1
        self.order_send_calls += 1
        raise AssertionError("order_send called")
