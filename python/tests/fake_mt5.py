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
                 symbol_currencies=None, raise_on=None, balance=100000.0, equity=99950.0,
                 positions=(), orders=(), deals=(), none_for=None, last_error_code=-10004,
                 leverage=30, margin_rate=1.5, account_overrides=None):
        self.balance, self.equity = balance, equity
        # margin = lots x contract x price / leverage x rate (FTMO US gold: 1.5 -> 1:20 on 1:30)
        self.leverage, self.margin_rate = leverage, margin_rate
        self.account_overrides = account_overrides or {}
        self.margin_requests = []
        # Read-only account records (lists of dicts in MT5 field names; see position()/order()/deal()).
        self.positions, self.orders, self.deals = list(positions), list(orders), list(deals)
        self.none_for = none_for or set()          # functions that return None (MT5 failure)
        self.last_error_code = last_error_code
        self.history_requests = []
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
    def last_error(self):
        return (1, "Success") if self.last_error_code == 1 else (self.last_error_code, "No IPC connection")

    def terminal_info(self):
        self._maybe_raise("terminal_info")
        return SimpleNamespace(connected=self.connected, trade_allowed=True)

    def account_info(self):
        self._maybe_raise("account_info")
        if not self.has_account:
            return None
        d = dict(login=self.login, server=self.server, company="FTMO S.R.O.",
                 currency=self.currency, margin_mode=self.margin_mode, leverage=self.leverage,
                 balance=self.balance, equity=self.equity, trade_allowed=True,
                 trade_expert=True, margin_so_mode=0, margin_so_call=100.0, margin_so_so=50.0)
        d.update(self.account_overrides)
        return SimpleNamespace(**d)

    def _currencies(self, name):
        return self.symbol_currencies.get(name, ("XAU", "USD"))

    def symbol_info(self, name):
        self._maybe_raise("symbol_info")
        if name not in self.symbols:
            return None
        base, profit = self._currencies(name)
        d = dict(GOLD, name=name, trade_mode=self.trade_mode, currency_base=base,
                 currency_profit=profit, margin_initial=0.0, margin_maintenance=0.0,
                 margin_hedged=50.0)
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

    # Read-only account records (Package 2).
    def positions_get(self, *a, **k):
        self._maybe_raise("positions_get")
        if "positions_get" in self.none_for:
            return None
        return tuple(SimpleNamespace(**r) for r in self.positions)

    def orders_get(self, *a, **k):
        self._maybe_raise("orders_get")
        if "orders_get" in self.none_for:
            return None
        return tuple(SimpleNamespace(**r) for r in self.orders)

    def history_deals_get(self, date_from, date_to, *a, **k):
        self._maybe_raise("history_deals_get")
        self.history_requests.append((date_from, date_to))
        if "history_deals_get" in self.none_for:
            return None
        return tuple(SimpleNamespace(**r) for r in self.deals if date_from <= r["time"] <= date_to)

    # Pure calculation in the real package (sends nothing): margin a hypothetical order needs.
    def order_calc_margin(self, action, symbol, volume, price):
        self._maybe_raise("order_calc_margin")
        self.margin_requests.append((action, symbol, volume, price))
        if "order_calc_margin" in self.none_for or symbol not in self.symbols:
            return None
        contract = self.spec_overrides.get("trade_contract_size", GOLD["trade_contract_size"])
        return round(volume * contract * price / self.leverage * self.margin_rate, 2)

    # Trading functions of the real package: must never be reached in Phase 1.
    def _trade(self, name):
        def f(*a, **k):
            self.trading_calls.append(name)
            raise AssertionError(f"{name} called")
        return f

    def __getattr__(self, name):
        if name in ("order_send", "order_check", "position_close", "Buy", "Sell", "Close"):
            return self._trade(name)
        raise AttributeError(name)

    @property
    def order_send_calls(self):
        return self.trading_calls.count("order_send")


# ---------- record builders (MT5 field names; times are server-clock seconds/ms) ----------

def position(ticket, magic, symbol="XAUUSD", type=0, volume=0.1, price_open=2650.0,
             price_current=2651.0, sl=2640.0, tp=0.0, profit=10.0, swap=0.0, time=1_765_620_000,
             comment="", identifier=None):
    return dict(ticket=ticket, identifier=identifier or ticket, time=time, time_msc=time * 1000,
                magic=magic, symbol=symbol, type=type, volume=volume, price_open=price_open,
                price_current=price_current, sl=sl, tp=tp, profit=profit, swap=swap,
                comment=comment)


def order(ticket, magic, symbol="XAUUSD", type=2, volume=0.1, price_open=2600.0, sl=2590.0,
          tp=0.0, time=1_765_620_000, comment=""):
    return dict(ticket=ticket, time_setup=time, time_setup_msc=time * 1000, magic=magic,
                symbol=symbol, type=type, volume_current=volume, price_open=price_open, sl=sl,
                tp=tp, comment=comment)


def deal(ticket, magic, time, symbol="XAUUSD", type=0, entry=0, volume=0.1, price=2650.0,
         profit=0.0, commission=0.0, swap=0.0, fee=0.0, position_id=None, order=None, comment=""):
    return dict(ticket=ticket, order=order or ticket, time=time, time_msc=time * 1000, type=type,
                entry=entry, magic=magic, position_id=position_id or ticket, symbol=symbol,
                volume=volume, price=price, profit=profit, commission=commission, swap=swap,
                fee=fee, comment=comment)
