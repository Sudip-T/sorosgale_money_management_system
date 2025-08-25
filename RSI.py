#!/usr/bin/env python3
"""
LIVE  RSI-3-ONLY  LOSS-RECOVERY BOT
BUY  : RSI-3 ≤ 20
SELL : RSI-3 ≥ 80
"""

from __future__ import annotations
import argparse, json, logging, os, re, time
from datetime import datetime
from typing import Tuple

import MetaTrader5 as mt5
import numpy as np
import pandas as pd
from selenium import webdriver
from selenium.webdriver.common.by import By
from selenium.webdriver.common.keys import Keys
from selenium.webdriver.support import expected_conditions as EC
from selenium.webdriver.support.ui import WebDriverWait

# ========= USER CONFIG =========
SYMBOL = "EURUSD"

# MT5 credentials – leave None to reuse the open terminal
MT5_LOGIN: int = 5037754844           # ← integer, no quotes
MT5_PASSWORD: str = ""        # ← keep secret
MT5_SERVER: str = "MetaQuotes-Demo"   # ← exact server name

# --- Pocket Option login ---
EMAIL    = ""
PASSWORD = ""

# Strategy thresholds
RSI_PERIOD  = 3
RSI_BUY_MAX = 20.0
RSI_SELL_MIN= 80.0

# Money management
BASE_STAKE_PCT      = 1.0
RECOVERY_TARGET_PCT = 0.7
MAX_RISK_PCT        = 15.0

# Runtime
EXPIRY_SECONDS  = 90
MAX_MT5_RETRIES = 3
SLEEP_IDLE      = 1
BALANCE_FILE    = "balance_history.json"
# ===============================

logging.basicConfig(level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s", datefmt="%H:%M:%S")

# ---------- Wilder RSI-3 ----------
def rsi_wilder(series: pd.Series, period: int = 3) -> pd.Series:
    delta = series.diff()
    up, dn = delta.clip(lower=0), -delta.clip(upper=0)
    roll_up = up.ewm(alpha=1/period, adjust=False).mean()
    roll_dn = dn.ewm(alpha=1/period, adjust=False).mean()
    rs = roll_up / (roll_dn + 1e-9)
    return 100 - 100 / (1 + rs)

# ---------- MT5 helpers ----------
def init_mt5():
    if not mt5.initialize(login=int(MT5_LOGIN) if MT5_LOGIN else None,
                           password=MT5_PASSWORD, server=MT5_SERVER):
        raise RuntimeError(f"MT5 init failed: {mt5.last_error()}")
    logging.info("✅ MT5 connected")

def last_closed_epoch() -> int:
    bar = mt5.copy_rates_from_pos(SYMBOL, mt5.TIMEFRAME_M1, 1, 1)
    return bar[0]["time"] if bar is not None else 0

def wait_new_closed(prev: int) -> int:
    while (ts := last_closed_epoch()) <= prev:
        time.sleep(SLEEP_IDLE)
    return ts

def fetch_rsi() -> float | None:
    """Return RSI-3 on last closed bar."""
    rates = mt5.copy_rates_from_pos(SYMBOL, mt5.TIMEFRAME_M1, 1, RSI_PERIOD + 1)
    if rates is None or len(rates) < RSI_PERIOD + 1:
        return None
    closes = pd.Series(r["close"] for r in rates)[::-1]  # newest last
    return float(rsi_wilder(closes, RSI_PERIOD).iloc[-1])

# ---------- Pocket-Option ----------
class Broker:
    BAL_JS = "span[class*=js-balance]"
    def __init__(self):
        opts = webdriver.ChromeOptions(); opts.add_argument("--start-maximized")
        self.drv = webdriver.Chrome(options=opts); self._login()

    def _login(self):
        self.drv.get("https://pocketoption.com/en/login/")
        WebDriverWait(self.drv,10).until(
            EC.visibility_of_element_located((By.NAME,"email"))).send_keys(EMAIL)
        self.drv.find_element(By.NAME,"password").send_keys(PASSWORD)
        self.drv.find_element(By.CSS_SELECTOR,'button[type="submit"]').click()
        input("🔐 Solve CAPTCHA then Enter …")
        logging.info("✅ Pocket-Option logged")

    def balance(self) -> float:
        raw = self.drv.execute_script(
            "return (document.querySelector(arguments[0])||{}).textContent||''", self.BAL_JS)
        m = re.search(r"[0-9]*\.?[0-9]+", raw.replace(",",""))
        if not m: raise RuntimeError("Balance parse failed")
        return float(m.group())

    def place(self, direction: int, amount: float):
        box = WebDriverWait(self.drv,10).until(
            EC.visibility_of_element_located((By.XPATH,
             '//div[contains(@class,"block--bet-amount")]//input[@type="text"]')))
        self.drv.execute_script("arguments[0].value='';", box); time.sleep(0.05)
        box.send_keys(f"{amount:.2f}")
        act = "Buy" if direction > 0 else "Sell"
        xpath = f"//span[contains(@class,'payout__text') and normalize-space(text())='{act}']"
        WebDriverWait(self.drv,5).until(EC.element_to_be_clickable((By.XPATH,xpath))).click()
        logging.info("🚀 %s $%.2f", act, amount)

    def result(self, bal_before: float) -> Tuple[bool,float]:
        time.sleep(EXPIRY_SECONDS)
        bal_after = self.balance()
        win = bal_after > bal_before + 0.005
        logging.info("💰 %s", "WIN✅" if win else "LOSS❌")
        hist = json.load(open(BALANCE_FILE)) if os.path.exists(BALANCE_FILE) else []
        hist.append({"time":datetime.now().isoformat(),"balance":bal_after})
        json.dump(hist, open(BALANCE_FILE,"w"), indent=2)
        return win, bal_after

# ---------- balance log ----------
def init_balance_file(bal: float):
    json.dump([{"time":datetime.now().isoformat(),"balance":bal}],
              open(BALANCE_FILE,"w"), indent=2)

# ---------- main loop ----------
def run(live: bool):
    init_mt5()
    br   = Broker() if live else None
    bal  = br.balance() if live else 1_000.0
    init_balance_file(bal)

    buf = 0.0
    ts  = last_closed_epoch()

    while True:
        try:
            ts = wait_new_closed(ts)

            for _ in range(MAX_MT5_RETRIES):
                rsi = fetch_rsi()
                if rsi is not None: break
                logging.warning("MT5 empty, retry …"); time.sleep(1)
            else: continue

            logging.info("RSI-3 %.2f", rsi)

            direction = 1 if rsi <= RSI_BUY_MAX else -1 if rsi >= RSI_SELL_MIN else 0
            if direction == 0: continue

            base   = bal * BASE_STAKE_PCT / 100
            target = bal * RECOVERY_TARGET_PCT / 100
            need   = buf + target
            stake  = max(base, round(need / 0.70, 2))
            cap    = bal * MAX_RISK_PCT / 100
            if stake > cap:
                logging.warning("Stake %.2f > cap %.2f – skip", stake, cap)
                continue

            logging.info("Signal %s | Stake %.2f | Buffer %.2f",
                         "BUY" if direction>0 else "SELL", stake, buf)

            if live:
                before = bal
                br.place(direction, stake)
                win, bal = br.result(before)
            else:
                win = np.random.rand() > 0.5
                bal += stake*0.7 if win else -stake

            buf = max(0, buf - stake*0.7) if win else buf + stake
            logging.info("Balance %.2f | Buffer %.2f", bal, buf)

        except KeyboardInterrupt:
            logging.info("👋 Exit")
            if br: br.drv.quit()
            mt5.shutdown(); break
        except Exception as e:
            logging.error("Error: %s", e, exc_info=True); time.sleep(5)

# ---------- CLI ----------
if __name__ == "__main__":
    cli = argparse.ArgumentParser()
    cli.add_argument("--live", action="store_true", help="open Chrome & trade")
    run(live=cli.parse_args().live)
