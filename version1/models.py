from typing import List, Optional, Tuple
from dataclasses import dataclass, field
from enum import Enum
from datetime import datetime
import pandas as pd


@dataclass
class SequenceRecord:
    """Data class to store sequence information"""
    sequence_id: int
    is_active: bool
    net_pl: float
    current_level:int
    trades: List['BinaryTradeRecord'] = field(default_factory=list)
    loss_accumulated: float = 0.0
    completed: bool = False
    target_achieved: bool = False

    # created_at: datetime = datetime.now()
    last_trade_amount: float = 0.0


class SignalType(Enum):
    CALL = "call"  # Buy signal (bull candle)
    PUT = "put"    # Sell signal (bear candle)
    NONE = "NONE"  # No signal

class TradeDirection(Enum):
    CALL = 1
    PUT = -1
    NONE = 0


@dataclass
class TradeSignal:
    """Represents a trading signal"""
    signal_type: SignalType
    # direction: TradeDirection
    confidence: float
    timestamp: datetime
    source_candle: 'Candle'
    reasoning:str


@dataclass
class TradeOrder:
    """Represents a trade order"""
    sequence_id: int
    direction: TradeDirection
    amount: float
    timestamp: datetime
    expiry_time: datetime
    signal: TradeSignal
    
    # Result tracking
    is_executed: bool = False
    is_completed: bool = False
    result: Optional[bool] = None  # True = win, False = loss, None = pending
    actual_payout: float = 0.0


@dataclass
class BinaryTradeRecord:
    """Data class to store individual trade information"""
    sequence_id: int
    amount: float
    direction: SignalType
    expiry_time: datetime
    balance_before: float = 0.0
    balance_after: float = 0.0
    trade_number: int = None

    # Result tracking
    is_executed: bool = False
    is_completed: bool = False
    net_pl: float = 0.0
    outcome:'TradeOutcome' = None

    # created_at: datetime = field(default_factory=datetime.now)


class TradeOutcome(Enum):
    WIN = "WIN"
    LOSS = "LOSS"
    BREAK_EVEN = "BREAK EVEN"  # For cases where strike price and closing price is same


@dataclass
class Candle:
    """Represents a price candle"""
    open: float
    high: float
    low: float
    close: float
    timestamp: datetime
    
    @property
    def is_bull(self) -> bool:
        """Check if candle is bullish (close > open)"""
        return self.close > self.open
    
    @property
    def is_bear(self) -> bool:
        """Check if candle is bearish (close < open)"""
        return self.close < self.open
    
    @property
    def body_size(self) -> float:
        """Get the size of the candle body"""
        return abs(self.close - self.open)
    
    @property
    def total_range(self) -> float:
        """Get the total range (high - low)"""
        return self.high - self.low
    
    @classmethod
    def from_row(cls, row: pd.Series) -> 'Candle':
        """Create Candle instance from pandas Series (CSV row)"""
        return cls(
            open=float(row['open']),
            high=float(row['high']),
            low=float(row['low']),
            close=float(row['close']),
            timestamp=row['datetime']  # Assuming datetime is already converted
        )
    
    def _generate_signal(self) -> TradeSignal:
        """
        Generate trading signal based on candle
        
        Simple logic: If last candle is bull, next trade is CALL (and vice versa)
        """
        if self.is_bull:
            signal_type = SignalType.CALL
            # direction = TradeDirection.CALL
            reasoning = f"Bull self: Close ({self.close}) > Open ({self.open})"
            confidence = min(0.9, 0.5 + (self.body_size / self.total_range) * 0.4)  # 0.5-0.9 based on body ratio
            
        elif self.is_bear:
            signal_type = SignalType.PUT
            # direction = TradeDirection.PUT
            reasoning = f"Bear self: Close ({self.close}) < Open ({self.open})"
            confidence = min(0.9, 0.5 + (self.body_size / self.total_range) * 0.4)
            
        else:
            # Doji or equal open/close
            signal_type = SignalType.NONE
            # direction = TradeDirection.NONE
            reasoning = f"Doji self: Close ({self.close}) = Open ({self.open})"
            confidence = 0.0
        
        signal = TradeSignal(
            signal_type=signal_type,
            # direction=direction,
            confidence=confidence,
            timestamp=datetime.now(),
            source_candle=self,
            reasoning=reasoning
        )
        
        return signal
    
    def check_signal_outcome(self, signal:TradeSignal) -> TradeOutcome:
        
        # # Calculate price movement from current close to next candle's close
        # price_movement = next_candle.close - self.close
        # movement_pct = (price_movement / self.close) * 100
        
        if signal == SignalType.CALL:
            if self.is_bull:
                return TradeOutcome.WIN
            elif self.is_bear:
                return TradeOutcome.LOSS
        elif signal == SignalType.PUT:
            if self.is_bull:
                return TradeOutcome.LOSS
            elif self.is_bear:
                return TradeOutcome.WIN
        
        return TradeOutcome.NEUTRAL, 0.0