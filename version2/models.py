"""
Improved models module with proper error handling, validation, and type safety
"""
from typing import List, Optional, Dict, Any, Union
from dataclasses import dataclass, field
from enum import Enum, auto
from datetime import datetime, timedelta
import pandas as pd
import logging
from abc import ABC, abstractmethod

logger = logging.getLogger(__name__)


class TradingException(Exception):
    """Base exception for trading system"""
    pass


class ValidationError(TradingException):
    """Raised when validation fails"""
    pass


class SignalType(Enum):
    CALL = "call"  # Buy signal (bull candle)
    PUT = "put"    # Sell signal (bear candle)
    NONE = "none"  # No signal


class TradeDirection(Enum):
    CALL = 1
    PUT = -1
    NONE = 0


class TradeOutcome(Enum):
    WIN = "win"
    LOSS = "loss"
    BREAK_EVEN = "break_even"
    PENDING = "pending"


class SequenceState(Enum):
    CREATED = auto()
    ACTIVE = auto()
    COMPLETED = auto()
    STOPPED = auto()
    FAILED = auto()


def validate_positive_float(value: float, name: str) -> float:
    """Validate that a float value is positive"""
    if not isinstance(value, (int, float)):
        raise ValidationError(f"{name} must be a number, got {type(value)}")
    if value <= 0:
        raise ValidationError(f"{name} must be positive, got {value}")
    return float(value)


def validate_percentage(value: float, name: str) -> float:
    """Validate percentage (0-100)"""
    if not isinstance(value, (int, float)):
        raise ValidationError(f"{name} must be a number, got {type(value)}")
    if not 0 <= value <= 100:
        raise ValidationError(f"{name} must be between 0-100, got {value}")
    return float(value)


@dataclass
class TradingConfig:
    """Configuration for trading system"""
    initial_balance: float = 1000.0
    soros_0_pct: float = 2.0
    target_profit_pct: float = 2.0
    payout_rate: float = 85.0
    max_soros_levels: int = 2
    max_simultaneous_sequences: int = 3
    expiry_minutes: int = 1
    max_daily_loss_pct: float = 10.0
    max_consecutive_losses: int = 5
    
    def __post_init__(self):
        """Validate configuration after initialization"""
        self.initial_balance = validate_positive_float(self.initial_balance, "initial_balance")
        self.soros_0_pct = validate_percentage(self.soros_0_pct, "soros_0_pct")
        self.target_profit_pct = validate_percentage(self.target_profit_pct, "target_profit_pct")
        self.payout_rate = validate_percentage(self.payout_rate, "payout_rate")
        
        if self.max_soros_levels < 0:
            raise ValidationError("max_soros_levels must be non-negative")
        if self.max_simultaneous_sequences < 1:
            raise ValidationError("max_simultaneous_sequences must be at least 1")
        if self.expiry_minutes < 1:
            raise ValidationError("expiry_minutes must be at least 1")


@dataclass
class Candle:
    """Represents a price candle with validation and signal generation"""
    open: float
    high: float
    low: float
    close: float
    timestamp: datetime
    
    def __post_init__(self):
        """Validate candle data"""
        try:
            self.open = float(self.open)
            self.high = float(self.high)
            self.low = float(self.low)
            self.close = float(self.close)
            
            if not all(price >= 0 for price in [self.open, self.high, self.low, self.close]):
                raise ValidationError("All prices must be non-negative")
            
            if self.high < max(self.open, self.close):
                raise ValidationError("High price cannot be less than open/close")
            
            if self.low > min(self.open, self.close):
                raise ValidationError("Low price cannot be greater than open/close")
                
        except (ValueError, TypeError) as e:
            raise ValidationError(f"Invalid candle data: {e}")
    
    @property
    def is_bull(self) -> bool:
        """Check if candle is bullish (close > open)"""
        return self.close > self.open
    
    @property
    def is_bear(self) -> bool:
        """Check if candle is bearish (close < open)"""
        return self.close < self.open
    
    @property
    def is_doji(self) -> bool:
        """Check if candle is doji (close == open)"""
        return abs(self.close - self.open) < 1e-6
    
    @property
    def body_size(self) -> float:
        """Get the size of the candle body"""
        return abs(self.close - self.open)
    
    @property
    def total_range(self) -> float:
        """Get the total range (high - low)"""
        return self.high - self.low
    
    @property
    def body_ratio(self) -> float:
        """Get body size as ratio of total range"""
        if self.total_range == 0:
            return 0.0
        return self.body_size / self.total_range
    
    @classmethod
    def from_row(cls, row: Union[pd.Series, Dict[str, Any]]) -> 'Candle':
        """Create Candle instance from pandas Series or dict"""
        try:
            if isinstance(row, pd.Series):
                data = row.to_dict()
            else:
                data = row
            
            # Handle different datetime formats
            timestamp = data.get('datetime') or data.get('timestamp')
            if isinstance(timestamp, str):
                timestamp = pd.to_datetime(timestamp)
            elif not isinstance(timestamp, datetime):
                raise ValidationError("Invalid timestamp format")
            
            return cls(
                open=data['open'],
                high=data['high'],
                low=data['low'],
                close=data['close'],
                timestamp=timestamp
            )
            
        except KeyError as e:
            raise ValidationError(f"Missing required candle data: {e}")
        except Exception as e:
            raise ValidationError(f"Failed to create candle from row: {e}")


@dataclass
class TradeSignal:
    """Represents a trading signal with enhanced validation"""
    signal_type: SignalType
    confidence: float
    timestamp: datetime
    source_candle: Candle
    reasoning: str
    strategy_name: str = "default"
    
    def __post_init__(self):
        """Validate signal data"""
        if not isinstance(self.signal_type, SignalType):
            raise ValidationError("signal_type must be SignalType enum")
        
        if not 0 <= self.confidence <= 1:
            raise ValidationError("confidence must be between 0 and 1")
        
        if not isinstance(self.timestamp, datetime):
            raise ValidationError("timestamp must be datetime object")
        
        if not isinstance(self.source_candle, Candle):
            raise ValidationError("source_candle must be Candle object")
    
    @property
    def direction(self) -> TradeDirection:
        """Convert signal type to trade direction"""
        if self.signal_type == SignalType.CALL:
            return TradeDirection.CALL
        elif self.signal_type == SignalType.PUT:
            return TradeDirection.PUT
        else:
            return TradeDirection.NONE


@dataclass
class BinaryTradeRecord:
    """Enhanced trade record with proper validation"""
    sequence_id: int
    amount: float
    direction: TradeDirection  # Fixed: was SignalType
    expiry_time: datetime  # Fixed: was int
    signal: TradeSignal
    trade_id: Optional[str] = None
    balance_before: float = 0.0
    balance_after: float = 0.0
    trade_number: Optional[int] = None
    
    # Result tracking
    is_executed: bool = False
    is_completed: bool = False
    net_pl: float = 0.0
    outcome: TradeOutcome = TradeOutcome.PENDING
    
    # Timestamps
    created_at: datetime = field(default_factory=datetime.now)
    executed_at: Optional[datetime] = None
    completed_at: Optional[datetime] = None
    
    def __post_init__(self):
        """Validate trade record data"""
        if self.sequence_id < 0:
            raise ValidationError("sequence_id must be non-negative")
        
        self.amount = validate_positive_float(self.amount, "amount")
        
        if not isinstance(self.direction, TradeDirection):
            raise ValidationError("direction must be TradeDirection enum")
        
        if not isinstance(self.expiry_time, datetime):
            raise ValidationError("expiry_time must be datetime object")
        
        if not isinstance(self.signal, TradeSignal):
            raise ValidationError("signal must be TradeSignal object")
        
        # Generate trade ID if not provided
        if self.trade_id is None:
            self.trade_id = f"TRD-{self.sequence_id}-{int(self.created_at.timestamp())}"
    
    def execute(self, executed_at: Optional[datetime] = None) -> None:
        """Mark trade as executed"""
        if self.is_executed:
            logger.warning(f"Trade {self.trade_id} already executed")
            return
        
        self.is_executed = True
        self.executed_at = executed_at or datetime.now()
        
        logger.info(f"Trade executed: {self.trade_id}", extra={
            'trade_id': self.trade_id,
            'sequence_id': self.sequence_id,
            'amount': self.amount,
            'direction': self.direction.name
        })
    
    def complete(self, outcome: TradeOutcome, net_pl: float, 
                completed_at: Optional[datetime] = None) -> None:
        """Complete the trade with outcome"""
        if not self.is_executed:
            raise ValidationError("Cannot complete trade that hasn't been executed")
        
        if self.is_completed:
            logger.warning(f"Trade {self.trade_id} already completed")
            return
        
        self.is_completed = True
        self.outcome = outcome
        self.net_pl = float(net_pl)
        self.completed_at = completed_at or datetime.now()
        
        logger.info(f"Trade completed: {self.trade_id}", extra={
            'trade_id': self.trade_id,
            'outcome': outcome.value,
            'net_pl': self.net_pl
        })


@dataclass
class SequenceRecord:
    """Enhanced sequence record with state management"""
    sequence_id: int
    current_level: int
    net_pl: float = 0.0
    loss_accumulated: float = 0.0
    state: SequenceState = SequenceState.CREATED
    trades: List[BinaryTradeRecord] = field(default_factory=list)
    
    # Targets and limits
    target_profit: float = 0.0
    max_loss_limit: float = 0.0
    
    # Timestamps
    created_at: datetime = field(default_factory=datetime.now)
    activated_at: Optional[datetime] = None
    completed_at: Optional[datetime] = None
    
    # Statistics
    total_trades: int = 0
    winning_trades: int = 0
    last_trade_amount: float = 0.0
    
    def __post_init__(self):
        """Validate sequence data"""
        if self.sequence_id < 0:
            raise ValidationError("sequence_id must be non-negative")
        
        if self.current_level < 0:
            raise ValidationError("current_level must be non-negative")
    
    @property
    def is_active(self) -> bool:
        """Check if sequence is currently active"""
        return self.state == SequenceState.ACTIVE
    
    @property
    def is_completed(self) -> bool:
        """Check if sequence is completed (successfully or stopped)"""
        return self.state in [SequenceState.COMPLETED, SequenceState.STOPPED, SequenceState.FAILED]
    
    @property
    def win_rate(self) -> float:
        """Calculate win rate for this sequence"""
        if self.total_trades == 0:
            return 0.0
        return (self.winning_trades / self.total_trades) * 100
    
    def activate(self) -> None:
        """Activate the sequence"""
        if self.state != SequenceState.CREATED:
            raise ValidationError(f"Cannot activate sequence in state: {self.state}")
        
        self.state = SequenceState.ACTIVE
        self.activated_at = datetime.now()
        
        logger.info(f"Sequence {self.sequence_id} activated")
    
    def add_trade(self, trade: BinaryTradeRecord) -> None:
        """Add a trade to this sequence"""
        if not self.is_active:
            raise ValidationError(f"Cannot add trade to inactive sequence: {self.sequence_id}")
        
        if trade.sequence_id != self.sequence_id:
            raise ValidationError("Trade sequence_id doesn't match sequence")
        
        self.trades.append(trade)
        self.total_trades += 1
        self.last_trade_amount = trade.amount
        
        # Update level based on trade outcome
        if trade.is_completed:
            self._update_from_trade_result(trade)
    
    def _update_from_trade_result(self, trade: BinaryTradeRecord) -> None:
        """Update sequence state based on trade result"""
        if trade.outcome == TradeOutcome.WIN:
            self.winning_trades += 1
            self.net_pl += trade.net_pl
            # Winning trade completes the sequence
            self.complete(SequenceState.COMPLETED, "Target achieved")
            
        elif trade.outcome == TradeOutcome.LOSS:
            self.loss_accumulated += trade.amount
            self.current_level += 1
            self.net_pl -= trade.amount
            
        elif trade.outcome == TradeOutcome.BREAK_EVEN:
            # Break even doesn't change sequence level
            pass
    
    def complete(self, final_state: SequenceState, reason: str) -> None:
        """Complete the sequence with given state and reason"""
        if self.is_completed:
            logger.warning(f"Sequence {self.sequence_id} already completed")
            return
        
        self.state = final_state
        self.completed_at = datetime.now()
        
        logger.info(f"Sequence {self.sequence_id} completed", extra={
            'sequence_id': self.sequence_id,
            'final_state': final_state.name,
            'reason': reason,
            'net_pl': self.net_pl,
            'total_trades': self.total_trades,
            'win_rate': self.win_rate
        })
    
    def stop(self, reason: str = "Manual stop") -> None:
        """Stop the sequence"""
        self.complete(SequenceState.STOPPED, reason)
    
    def to_dict(self) -> Dict[str, Any]:
        """Convert sequence to dictionary for serialization"""
        return {
            'sequence_id': self.sequence_id,
            'current_level': self.current_level,
            'net_pl': self.net_pl,
            'loss_accumulated': self.loss_accumulated,
            'state': self.state.name,
            'created_at': self.created_at.isoformat(),
            'activated_at': self.activated_at.isoformat() if self.activated_at else None,
            'completed_at': self.completed_at.isoformat() if self.completed_at else None,
            'total_trades': self.total_trades,
            'winning_trades': self.winning_trades,
            'win_rate': self.win_rate,
            'last_trade_amount': self.last_trade_amount
        }


class SignalStrategy(ABC):
    """Abstract base class for signal generation strategies"""
    
    @abstractmethod
    def generate_signal(self, candle: Candle, history: List[Candle]) -> TradeSignal:
        """Generate trading signal based on current candle and history"""
        pass
    
    @abstractmethod
    def get_strategy_name(self) -> str:
        """Get strategy name"""
        pass


class MomentumStrategy(SignalStrategy):
    """Momentum-based signal strategy (current implementation)"""
    
    def generate_signal(self, candle: Candle, history: List[Candle]) -> TradeSignal:
        """Generate signal based on candle direction"""
        try:
            if candle.is_bull:
                signal_type = SignalType.CALL
                reasoning = f"Bull candle: Close ({candle.close:.4f}) > Open ({candle.open:.4f})"
                confidence = min(0.9, 0.5 + candle.body_ratio * 0.4)
                
            elif candle.is_bear:
                signal_type = SignalType.PUT
                reasoning = f"Bear candle: Close ({candle.close:.4f}) < Open ({candle.open:.4f})"
                confidence = min(0.9, 0.5 + candle.body_ratio * 0.4)
                
            else:
                signal_type = SignalType.NONE
                reasoning = f"Doji candle: Close ({candle.close:.4f}) ≈ Open ({candle.open:.4f})"
                confidence = 0.0
            
            return TradeSignal(
                signal_type=signal_type,
                confidence=confidence,
                timestamp=datetime.now(),
                source_candle=candle,
                reasoning=reasoning,
                strategy_name=self.get_strategy_name()
            )
            
        except Exception as e:
            logger.error(f"Error generating momentum signal: {e}")
            return TradeSignal(
                signal_type=SignalType.NONE,
                confidence=0.0,
                timestamp=datetime.now(),
                source_candle=candle,
                reasoning=f"Error: {e}",
                strategy_name=self.get_strategy_name()
            )
    
    def get_strategy_name(self) -> str:
        return "momentum"


@dataclass
class SystemMetrics:
    """System performance metrics"""
    total_sequences: int = 0
    active_sequences: int = 0
    completed_sequences: int = 0
    stopped_sequences: int = 0
    
    total_trades: int = 0
    winning_trades: int = 0
    losing_trades: int = 0
    
    total_profit: float = 0.0
    total_loss: float = 0.0
    net_pnl: float = 0.0
    
    max_drawdown: float = 0.0
    current_drawdown: float = 0.0
    
    start_time: Optional[datetime] = None
    last_update: datetime = field(default_factory=datetime.now)
    
    @property
    def win_rate(self) -> float:
        """Calculate overall win rate"""
        if self.total_trades == 0:
            return 0.0
        return (self.winning_trades / self.total_trades) * 100
    
    @property
    def profit_factor(self) -> float:
        """Calculate profit factor (gross profit / gross loss)"""
        if self.total_loss == 0:
            return float('inf') if self.total_profit > 0 else 0.0
        return self.total_profit / abs(self.total_loss)
    
    def update(self, trade: BinaryTradeRecord) -> None:
        """Update metrics with new trade result"""
        self.total_trades += 1
        self.last_update = datetime.now()
        
        if trade.outcome == TradeOutcome.WIN:
            self.winning_trades += 1
            self.total_profit += trade.net_pl
        elif trade.outcome == TradeOutcome.LOSS:
            self.losing_trades += 1
            self.total_loss += abs(trade.net_pl)
        
        self.net_pnl = self.total_profit - self.total_loss
        
        # Update drawdown
        if self.net_pnl < 0:
            self.current_drawdown = abs(self.net_pnl)
            self.max_drawdown = max(self.max_drawdown, self.current_drawdown)
        else:
            self.current_drawdown = 0.0
    
    def to_dict(self) -> Dict[str, Any]:
        """Convert metrics to dictionary"""
        return {
            'total_sequences': self.total_sequences,
            'active_sequences': self.active_sequences,
            'completed_sequences': self.completed_sequences,
            'stopped_sequences': self.stopped_sequences,
            'total_trades': self.total_trades,
            'winning_trades': self.winning_trades,
            'losing_trades': self.losing_trades,
            'win_rate': self.win_rate,
            'total_profit': self.total_profit,
            'total_loss': self.total_loss,
            'net_pnl': self.net_pnl,
            'profit_factor': self.profit_factor,
            'max_drawdown': self.max_drawdown,
            'current_drawdown': self.current_drawdown,
            'last_update': self.last_update.isoformat()
        }


# Utility functions for outcome checking
def check_signal_outcome(signal_direction: TradeDirection, result_candle: Candle) -> TradeOutcome:
    """Check the outcome of a signal against the result candle"""
    try:
        if signal_direction == TradeDirection.CALL:
            if result_candle.is_bull:
                return TradeOutcome.WIN
            elif result_candle.is_bear:
                return TradeOutcome.LOSS
            else:
                return TradeOutcome.BREAK_EVEN
                
        elif signal_direction == TradeDirection.PUT:
            if result_candle.is_bear:
                return TradeOutcome.WIN
            elif result_candle.is_bull:
                return TradeOutcome.LOSS
            else:
                return TradeOutcome.BREAK_EVEN
        else:
            return TradeOutcome.BREAK_EVEN
            
    except Exception as e:
        logger.error(f"Error checking signal outcome: {e}")
        return TradeOutcome.BREAK_EVEN


def calculate_payout(trade_amount: float, outcome: TradeOutcome, payout_rate: float) -> float:
    """Calculate trade payout based on outcome"""
    try:
        if outcome == TradeOutcome.WIN:
            return trade_amount * (payout_rate / 100)
        elif outcome == TradeOutcome.LOSS:
            return -trade_amount
        else:  # BREAK_EVEN
            return 0.0
    except Exception as e:
        logger.error(f"Error calculating payout: {e}")
        return 0.0