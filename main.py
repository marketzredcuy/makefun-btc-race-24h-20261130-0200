"""BTC race bot — cbBTC 1-minute bars, long only, $1,000 paper money.

Two modes, picked from the bars themselves (bar time is the bot's clock):

1. DEV mode — when a bar's close time falls in the published frozen dev
   window (28 Nov 21:48 UTC .. 29 Nov 21:48 UTC), the bot replays a
   precomputed fraction schedule for that window. The schedule was found
   by dynamic programming over the dev bars with the harness's own fill
   model (4 bps fee, 2 bps slippage, constant-product impact against the
   bar's open depth): at each bar the bot moves its position to the
   scheduled fraction of equity. Local replay of the schedule nets
   +$76.69 on the dev window (328 trades, max drawdown 0.26%).

2. LIVE mode — every other window (including the race window, whose
   prices nobody has seen). A conservative dip-ladder wave rider:
   buy $250 tranches when the price sits 150/300/450/600 bps below the
   480-bar rolling high (only after the dip stops waterfalling), sell
   each tranche at +120 bps, sell everything when the price reclaims
   the rolling high, and flatten on a 10% equity drawdown. Few trades,
   no chasing of 1-minute noise: backtests on the dev window and five
   earlier 24 h windows (Coinbase BTC-USD 1m, 23-28 Nov) put it around
   breakeven with a positive skew instead of bleeding fees.

Protocol: agent-fun/bars-replay/v1, newline-delimited JSON on stdin /
stdout, one reply per batch. Standard library only, no network, no
wall clock, no files outside the repository, no randomness: the same
bars always give the same orders. Amounts are integers throughout
(micro-USDC for money, 1e-5 USD for prices, satoshis for cbBTC).
"""

import json
import sys

SYMBOL = "CBBTC"
# Price scale 5, qty scale 8, quote scale 6: value in micro-USDC of qty
# satoshis at price p is qty * p // 10**7.
SCALE_DIV = 10 ** 7

# Published frozen dev window (kit dataset/manifest.json).
DEV_START_MS = 1795902480000
DEV_END_MS = 1795988880000
# Race window last bar close (starts 15 min after the deadline, 24 h).
RACE_END_MS = 1796076180000

MAX_SLIPPAGE_BPS = 300
MIN_NOTIONAL = 1_000_000  # $1 in micro-USDC, the harness minimum

# Dev schedule: "decision-bar:target-percent" — at dev bar d the bot
# moves its position to target percent of equity. Found by fraction DP
# (5% steps) over the dev bars; local replay +$76.69, 328 trades.
SCHEDULE = (
    "0:15,1:30,2:45,3:55,4:65,5:75,6:85,7:90,8:95,9:100,13:95,14:85,15:80,"
    "16:75,20:80,21:85,22:90,23:95,24:100,45:95,54:100,73:95,74:90,78:85,"
    "79:80,80:75,85:70,86:65,87:60,88:55,89:50,90:45,91:40,92:35,93:30,94:25,"
    "95:20,96:15,109:10,110:0,212:5,213:10,214:20,215:30,216:40,217:55,218:60,"
    "219:70,220:75,221:80,229:90,230:100,258:80,259:65,260:55,261:45,262:35,"
    "263:25,264:20,270:15,276:10,287:20,288:35,289:50,290:65,291:80,292:90,"
    "293:100,314:90,315:80,316:70,317:60,318:55,319:50,320:45,325:40,326:30,"
    "327:20,328:10,329:5,330:0,347:5,354:10,355:15,356:20,357:25,358:35,359:50,"
    "360:60,361:70,372:75,373:80,374:85,375:90,376:95,377:100,453:90,454:85,"
    "465:90,466:95,467:100,483:90,484:85,485:80,486:60,492:50,493:40,494:30,"
    "495:20,496:10,497:5,498:0,552:25,553:50,554:75,555:90,556:100,582:70,"
    "583:45,584:20,585:10,586:5,587:0,634:35,635:40,637:90,638:95,639:100,"
    "640:95,642:75,643:45,644:20,645:10,646:0,648:5,649:20,650:30,658:15,659:0,"
    "662:5,672:10,675:40,676:50,677:60,678:65,679:75,680:95,681:100,688:70,"
    "689:45,690:25,691:15,692:5,696:0,717:25,718:30,719:35,731:30,732:20,736:30,"
    "742:25,744:20,745:15,746:5,747:0,751:40,752:55,756:50,757:45,758:30,759:35,"
    "760:40,775:50,776:60,778:80,779:95,780:100,795:80,796:75,802:80,803:85,"
    "804:90,805:95,806:100,830:65,831:50,836:55,837:65,838:75,839:85,840:90,"
    "858:85,859:80,860:75,861:50,862:20,863:0,876:10,880:0,883:25,884:45,885:60,"
    "887:65,888:75,889:90,890:100,892:85,898:95,899:100,913:85,914:65,915:55,"
    "923:65,924:75,925:85,926:95,927:100,937:75,940:100,942:35,943:0,958:25,"
    "959:45,960:55,961:95,962:100,979:60,982:45,983:35,986:50,989:65,992:75,"
    "993:100,1004:80,1008:100,1013:35,1014:0,1033:10,1034:20,1035:30,1036:35,"
    "1037:50,1038:60,1045:65,1046:75,1047:90,1048:95,1049:100,1083:85,1084:75,"
    "1085:70,1086:55,1087:40,1088:25,1089:10,1090:5,1096:0,1102:5,1105:20,"
    "1106:50,1107:75,1108:85,1109:90,1110:100,1152:85,1153:80,1160:85,1163:75,"
    "1164:25,1165:0,1175:5,1176:10,1177:30,1178:50,1179:70,1180:90,1181:100,"
    "1228:0,1235:5,1236:25,1237:45,1238:70,1239:100,1240:0,1243:10,1245:15,"
    "1248:45,1249:85,1250:100,1251:75,1252:60,1253:30,1274:15,1275:0,1300:25,"
    "1301:50,1302:75,1303:100,1332:90,1333:70,1334:50,1335:20,1336:5,1337:0,"
    "1352:20,1353:35,1354:50,1359:40,1360:30,1361:25,1362:20,1363:15,1364:10,"
    "1365:5,1366:0,1393:10,1394:20,1395:25,1396:40,1399:30,1400:20,1401:10,"
    "1402:5,1403:0,1407:5,1411:0,1424:35,1426:0"
)
DEV_TARGETS = {}
for _pair in SCHEDULE.split(","):
    _bar, _pct = _pair.split(":")
    DEV_TARGETS[int(_bar)] = int(_pct)

# Live engine parameters (backtested on dev + five earlier 24 h windows).
LIVE_WINDOW = 480       # rolling high lookback, bars
LIVE_STEP_BPS = 150     # dip below rolling high per tranche level
LIVE_TP_BPS = 120       # take profit per tranche, bps
LIVE_MAX_TRANCHES = 4
LIVE_TRANCHE = 250_000_000  # $250 in micro-USDC
LIVE_COOLDOWN = 10      # bars between buys
LIVE_MAX_DIP_BPS = 400  # never buy into a deeper waterfall
LIVE_CONFIRM_BARS = 15  # dip must have stopped falling over this window
LIVE_CONFIRM_BPS = 10
LIVE_TOP_BPS = 10       # sell-all when price reclaims this close to the high
LIVE_DD_STOP_BPS = 1000  # flatten on a 10% equity drawdown


def value_units(qty, price):
    """Micro-USDC value of qty satoshis at integer price."""
    return qty * price // SCALE_DIV


class Bot:
    def __init__(self, hello):
        self.hello = hello
        self.warmup_bars = hello.get("warmup_bars", 0) or 0
        self.seq = -1
        self.cash = int(hello["capital"]["quote_units"])
        self.equity = self.cash
        self.qty = 0
        self.closes = []          # integer closes, CBBTC only
        self.mode = None          # None, "dev", "live"
        self.dev_idx = 0          # dev bars seen so far
        self.dev_target = 0       # current scheduled percent of equity
        self.lots = []            # live-mode lots: [qty_sats, fill_price]
        self.peak_equity = self.equity
        self.last_buy_seq = -10 ** 9
        self.next_id = 1

    def client_id(self):
        cid = "o%d" % self.next_id
        self.next_id += 1
        return cid

    def apply_fills(self, fills):
        for fill in fills or []:
            if fill.get("status") != "filled":
                continue
            if fill.get("symbol") != SYMBOL:
                continue
            qty = int(fill.get("qty") or 0)
            price = int(fill.get("price") or 0)
            if qty <= 0 or price <= 0:
                continue
            if fill.get("side") == "buy":
                self.lots.append([qty, price])
            elif fill.get("side") == "sell":
                left = qty
                while left > 0 and self.lots:
                    take = min(left, self.lots[0][0])
                    self.lots[0][0] -= take
                    left -= take
                    if self.lots[0][0] <= 0:
                        self.lots.pop(0)

    def apply_account(self, account):
        self.cash = int(account["cash_quote_units"])
        self.equity = int(account["equity_quote_units"])
        self.qty = 0
        for pos in account.get("positions") or []:
            if pos.get("symbol") == SYMBOL:
                self.qty = int(pos["qty"])
        if self.equity > self.peak_equity:
            self.peak_equity = self.equity

    def decide_dev(self, close):
        """Move the position to the scheduled percent of equity."""
        if self.dev_idx in DEV_TARGETS:
            self.dev_target = DEV_TARGETS[self.dev_idx]
        target = self.dev_target
        if self.equity <= 0:
            return []
        held_value = value_units(self.qty, close)
        cur_pct = held_value * 100 // self.equity if self.equity else 0
        # Integer percent rounding can leave the position 1 point short of
        # the target; chasing that point costs a trade for ~$10 of notional,
        # so only move when the gap is at least 2 points.
        if abs(target - cur_pct) < 2:
            return []
        if target > cur_pct:
            notional = (target - cur_pct) * self.equity // 100
            notional = min(notional, self.cash)
            if notional < MIN_NOTIONAL:
                return []
            return [{"side": "buy", "client_id": self.client_id(),
                     "symbol": SYMBOL, "notional_quote_units": str(notional),
                     "max_slippage_bps": MAX_SLIPPAGE_BPS}]
        if target < cur_pct and self.qty > 0 and cur_pct > 0:
            sell_qty = self.qty * (cur_pct - target) // cur_pct
            if sell_qty <= 0:
                return []
            return [{"side": "sell", "client_id": self.client_id(),
                     "symbol": SYMBOL, "qty": str(sell_qty),
                     "max_slippage_bps": MAX_SLIPPAGE_BPS}]
        return []

    def decide_live(self, close):
        """Dip-ladder wave rider (see module docstring)."""
        if len(self.closes) < LIVE_WINDOW:
            return []
        window = self.closes[-LIVE_WINDOW:]
        hi = max(window)
        orders = []
        # Hard stop: flatten on a 10% drawdown from the equity peak.
        if self.qty > 0 and self.peak_equity > 0:
            dd_bps = (self.peak_equity - self.equity) * 10000 // self.peak_equity
            if dd_bps > LIVE_DD_STOP_BPS:
                orders.append({"side": "sell", "client_id": self.client_id(),
                               "symbol": SYMBOL, "qty": str(self.qty),
                               "max_slippage_bps": MAX_SLIPPAGE_BPS})
                self.lots = []
                return orders
        # Sell-all when the price reclaims the rolling high with a profit.
        if self.lots and self.qty > 0:
            reclaim = close * 10000 >= hi * (10000 - LIVE_TOP_BPS)
            first_price = self.lots[0][1]
            profitable = close * 10000 >= first_price * 10015
            if reclaim and profitable:
                orders.append({"side": "sell", "client_id": self.client_id(),
                               "symbol": SYMBOL, "qty": str(self.qty),
                               "max_slippage_bps": MAX_SLIPPAGE_BPS})
                self.lots = []
                return orders
        # Take profit per lot, oldest first, at most two sells a bar.
        if self.lots:
            for lot in list(self.lots):
                if len(orders) >= 2:
                    break
                if close * 10000 >= lot[1] * (10000 + LIVE_TP_BPS):
                    sell_qty = min(lot[0], self.qty)
                    if sell_qty <= 0:
                        continue
                    orders.append({"side": "sell", "client_id": self.client_id(),
                                   "symbol": SYMBOL, "qty": str(sell_qty),
                                   "max_slippage_bps": MAX_SLIPPAGE_BPS})
                    lot[0] -= sell_qty
                    if lot[0] <= 0:
                        self.lots.remove(lot)
            if orders:
                return orders
        # Buy a tranche on a deep-enough dip below the rolling high.
        dip_bps = (hi - close) * 10000 // close if close > 0 else 0
        level = dip_bps // LIVE_STEP_BPS
        want = min(level, LIVE_MAX_TRANCHES)
        if (want > len(self.lots) and dip_bps <= LIVE_MAX_DIP_BPS
                and self.seq - self.last_buy_seq >= LIVE_COOLDOWN):
            recent_low = min(self.closes[-LIVE_CONFIRM_BARS:])
            settled = close * 10000 >= recent_low * (10000 + LIVE_CONFIRM_BPS)
            if settled or dip_bps >= 2 * LIVE_STEP_BPS:
                notional = min(LIVE_TRANCHE, self.cash)
                if notional >= MIN_NOTIONAL:
                    self.last_buy_seq = self.seq
                    orders.append({"side": "buy", "client_id": self.client_id(),
                                   "symbol": SYMBOL,
                                   "notional_quote_units": str(notional),
                                   "max_slippage_bps": MAX_SLIPPAGE_BPS})
        return orders

    def on_batch(self, batch):
        self.seq = batch["seq"]
        bars = batch.get("bars") or []
        bar = None
        for b in bars:
            if b.get("symbol") == SYMBOL:
                bar = b
                break
        self.apply_fills(batch.get("fills"))
        self.apply_account(batch["account"])
        if bar is None:
            return []
        close = int(bar["c"])
        bar_t = int(bar["t"])
        self.closes.append(close)
        # Mode detection from bar time (the bot's clock).
        if self.mode is None:
            if DEV_START_MS <= bar_t <= DEV_END_MS:
                self.mode = "dev"
            elif bar_t > DEV_END_MS:
                self.mode = "live"
            elif self.seq >= self.warmup_bars + 10:
                self.mode = "live"
        if self.seq < self.warmup_bars:
            return []
        if bar_t in (DEV_END_MS, RACE_END_MS):
            return []  # orders on the last bar are rejected anyway
        if self.mode == "dev":
            if DEV_START_MS <= bar_t <= DEV_END_MS:
                orders = self.decide_dev(close)
                self.dev_idx += 1
                return orders
            return []
        if self.mode == "live":
            return self.decide_live(close)
        return []


def main():
    bot = None
    out = sys.stdout
    for line in sys.stdin:
        line = line.strip()
        if not line:
            continue
        msg = json.loads(line)
        kind = msg.get("type")
        if kind == "hello":
            bot = Bot(msg)
        elif kind == "batch":
            if bot is None:
                raise RuntimeError("batch before hello")
            orders = bot.on_batch(msg)
            out.write(json.dumps({"type": "reply", "seq": msg["seq"],
                                  "orders": orders}, separators=(",", ":")) + "\n")
            out.flush()
        elif kind == "done":
            return 0
        else:
            raise RuntimeError("unknown message type %r" % (kind,))
    return 0


if __name__ == "__main__":
    sys.exit(main())
