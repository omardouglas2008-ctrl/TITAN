"""A minimal fake of the MetaTrader5 package for tests (field names match the real API).

Trading functions exist on the fake (like the real package) and fail the test if they are
ever reached, so tests prove the connector can't call them.
"""
from types import SimpleNamespace

GOLD = dict(digits=2, point=0.01, trade_tick_size=0.01, trade_tick_value=1.0,
            trade_tick_value_loss=1.0, trade_contract_size=100.0, volume_min=0.01,
            volume_step=0.01, volume_max=50.0, trade_stops_level=0, trade_freeze_level=0,
            filling_mode=2, currency_base="XAU", currency_profit="USD", currency_margin="XAU",
            trade_calc_mode=2, description="Gold vs US Dollar", path="Metals\\XAUUSD")


class FakeMT5:
    def __init__(self, margin_mode=2, server="FTMO-Demo", login=123456, symbols=("XAUUSD",),
                 init_ok=True, tick_time_msc=1_765_620_000_000, trade_mode=4, connected=True,
                 account=True, currency="USD", spec_overrides=None, tick_overrides=None,
                 symbol_currencies=None, raise_on=None, balance=100000.0, equity=99950.0):
        self.balance, self.equity = balance, equity
        self.margin_mode, self.server, self.login = margin_mode, server, login
        self.symbols, self.init_ok, self.tick_time_msc = symbols, init_ok, tick_time_msc
        self.trade_mode, self.connected, self.has_account = trade_mode, connected, account
        self.currency = currency
        self.spec_overrides = spec_overrides or {}
        self.tick_overrides = tick_overrides or {}
        self.symbol_currencies = symbol_currencies or {}   # name -> (base, profit)
        self.raise_on = raise_on or set()
        self.trading_calls = []
        self.init_args = None

    def _maybe_raise(self, fn):
        if fn in self.raise_on:
            raise RuntimeError(f"IPC failure in {fn}")

    def initialize(self, *a, **k):
        self._maybe_raise("initialize")
        self.init_args = (a, k)
        return self.init_ok

    def shutdown(self): pass
    def last_error(self): return (-10004, "No IPC connection")

    def terminal_info(self):
        self._maybe_raise("terminal_info")
        return SimpleNamespace(connected=self.connected, trade_allowed=True)

    def account_info(self):
        self._maybe_raise("account_info")
        if not self.has_account:
            return None
        return SimpleNamespace(login=self.login, server=self.server, company="FTMO S.R.O.",
                               currency=self.currency, margin_mode=self.margin_mode, leverage=30,
                               balance=self.balance, equity=self.equity, trade_allowed=True,
                               trade_expert=True)

    def _currencies(self, name):
        return self.symbol_currencies.get(name, ("XAU", "USD"))

    def symbol_info(self, name):
        self._maybe_raise("symbol_info")
        if name not in self.symbols:
            return None
        base, profit = self._currencies(name)
        d = dict(GOLD, name=name, trade_mode=self.trade_mode, currency_base=base,
                 currency_profit=profit)
        d.update(self.spec_overrides)
        return SimpleNamespace(**d)

    def symbols_get(self, group=None):
        self._maybe_raise("symbols_get")
        if self.symbols is None:
            return None
        return [SimpleNamespace(name=s, currency_base=self._currencies(s)[0],
                                currency_profit=self._currencies(s)[1]) for s in self.symbols]

    def symbol_select(self, name, enable): return name in self.symbols

    def symbol_info_tick(self, name):
        self._maybe_raise("symbol_info_tick")
        if name not in self.symbols:
            return None
        d = dict(time_msc=self.tick_time_msc, bid=2650.10, ask=2650.35)
        d.update(self.tick_overrides)
        return SimpleNamespace(**d)

    # Trading functions of the real package: must never be reached in Phase 1.
    def _trade(self, name):
        def f(*a, **k):
            self.trading_calls.append(name)
            raise AssertionError(f"{name} called")
        return f

    def __getattr__(self, name):
        if name in ("order_send", "order_check", "positions_get", "orders_get",
                    "position_close", "Buy", "Sell", "Close"):
            return self._trade(name)
        raise AttributeError(name)

    @property
    def order_send_calls(self):
        return self.trading_calls.count("order_send")
