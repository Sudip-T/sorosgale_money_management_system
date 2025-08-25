"""
Improved TradeManager with comprehensive error handling, validation, and order management
"""
import logging
from typing import Optional, Dict, List, Tuple
from datetime import datetime, timedelta
from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from enum import Enum

from version2.models import (
    BinaryTradeRecord, TradeSignal, TradeDirection, TradeOutcome, 
    Candle, SignalType, TradingConfig, ValidationError, TradingException,
    check_signal_outcome, calculate_payout
)

logger = logging.getLogger(__name__)


class TradeManagerException(TradingException):
    """Exception specific to trade management"""
    pass


class OrderExecutionError(TradeManagerException):
    """Raised when order execution fails"""
    pass


class OrderProcessingError(TradeManagerException):
    """Raised when order processing fails"""
    pass


@dataclass
class TradeStatistics:
    """Trade statistics tracking"""
    total_orders_created: int = 0
    total_orders_executed: int = 0
    total_orders_completed: int = 0
    total_orders_failed: int = 0
    
    execution_success_rate: float = 0.0
    completion_success_rate: float = 0.0
    
    total_volume: float = 0.0
    total_payout: float = 0.0
    net_result: float = 0.0
    
    winning_orders: int = 0
    losing_orders: int = 0
    breakeven_orders: int = 0
    
    average_trade_size: float = 0.0
    largest_win: float = 0.0
    largest_loss: float = 0.0
    
    last_updated: datetime = field(default_factory=datetime.now)
    
    def update(self, trade: BinaryTradeRecord) -> None:
        """Update statistics with completed trade"""
        try:
            if trade.is_completed:
                self.total_orders_completed += 1
                self.total_volume += trade.amount
                self.net_result += trade.net_pl
                
                if trade.outcome == TradeOutcome.WIN:
                    self.winning_orders += 1
                    self.total_payout += trade.net_pl
                    self.largest_win = max(self.largest_win, trade.net_pl)
                elif trade.outcome == TradeOutcome.LOSS:
                    self.losing_orders += 1
                    self.largest_loss = min(self.largest_loss, trade.net_pl)
                else:  # BREAK_EVEN
                    self.breakeven_orders += 1
                
                # Update rates
                if self.total_orders_created > 0:
                    self.execution_success_rate = (self.total_orders_executed / self.total_orders_created) * 100
                    self.completion_success_rate = (self.total_orders_completed / self.total_orders_executed) * 100 if self.total_orders_executed > 0 else 0
                
                # Update average trade size
                if self.total_orders_completed > 0:
                    self.average_trade_size = self.total_volume / self.total_orders_completed
                
                self.last_updated = datetime.now()
                
        except Exception as e:
            logger.error(f"Error updating trade statistics: {e}")
    
    @property
    def win_rate(self) -> float:
        """Calculate win rate"""
        completed = self.winning_orders + self.losing_orders + self.breakeven_orders
        return (self.winning_orders / completed * 100) if completed > 0 else 0.0
    
    @property
    def profit_factor(self) -> float:
        """Calculate profit factor"""
        gross_loss = abs(sum(trade.net_pl for trade in [] if trade.outcome == TradeOutcome.LOSS))
        return (self.total_payout / gross_loss) if gross_loss > 0 else float('inf')
    
    def to_dict(self) -> Dict:
        """Convert to dictionary"""
        return {
            'total_orders_created': self.total_orders_created,
            'total_orders_executed': self.total_orders_executed,
            'total_orders_completed': self.total_orders_completed,
            'total_orders_failed': self.total_orders_failed,
            'execution_success_rate': round(self.execution_success_rate, 2),
            'completion_success_rate': round(self.completion_success_rate, 2),
            'total_volume': round(self.total_volume, 2),
            'total_payout': round(self.total_payout, 2),
            'net_result': round(self.net_result, 2),
            'winning_orders': self.winning_orders,
            'losing_orders': self.losing_orders,
            'breakeven_orders': self.breakeven_orders,
            'win_rate': round(self.win_rate, 2),
            'profit_factor': round(self.profit_factor, 2) if self.profit_factor != float('inf') else 'inf',
            'average_trade_size': round(self.average_trade_size, 2),
            'largest_win': round(self.largest_win, 2),
            'largest_loss': round(self.largest_loss, 2),
            'last_updated': self.last_updated.isoformat()
        }


class OrderValidator:
    """Validator for trade orders"""
    
    @staticmethod
    def validate_trade_amount(amount: float) -> float:
        """Validate trade amount"""
        if not isinstance(amount, (int, float)):
            raise ValidationError("Trade amount must be a number")
        
        if amount <= 0:
            raise ValidationError("Trade amount must be positive")
        
        if amount > 10000:  # Arbitrary large amount check
            raise ValidationError(f"Trade amount too large: ${amount}")
        
        return round(float(amount), 2)
    
    @staticmethod
    def validate_expiry_time(expiry_time: datetime) -> datetime:
        """Validate expiry time"""
        if not isinstance(expiry_time, datetime):
            raise ValidationError("Expiry time must be datetime object")
        
        now = datetime.now()
        if expiry_time <= now:
            raise ValidationError("Expiry time must be in the future")
        
        # Check reasonable expiry range (1 minute to 24 hours)
        time_diff = expiry_time - now
        if time_diff.total_seconds() < 60:
            raise ValidationError("Expiry time too soon (minimum 1 minute)")
        
        if time_diff.total_seconds() > 86400:  # 24 hours
            raise ValidationError("Expiry time too far (maximum 24 hours)")
        
        return expiry_time
    
    @staticmethod
    def validate_signal(signal: TradeSignal) -> TradeSignal:
        """Validate trading signal"""
        if not isinstance(signal, TradeSignal):
            raise ValidationError("Invalid signal object")
        
        if signal.signal_type == SignalType.NONE:
            raise ValidationError("Cannot create order with NONE signal")
        
        if signal.confidence <= 0:
            raise ValidationError("Signal confidence must be positive")
        
        return signal


class TradeExecutor(ABC):
    """Abstract base class for trade execution"""
    
    @abstractmethod
    def execute_order(self, order: BinaryTradeRecord) -> bool:
        """Execute trade order"""
        pass
    
    @abstractmethod
    def is_ready(self) -> bool:
        """Check if executor is ready"""
        pass


class SimulatedTradeExecutor(TradeExecutor):
    """Simulated trade executor for backtesting"""
    
    def __init__(self, execution_delay_ms: int = 100, failure_rate: float = 0.0):
        self.execution_delay_ms = execution_delay_ms
        self.failure_rate = failure_rate  # Simulate execution failures
        self.execution_count = 0
        
    def execute_order(self, order: BinaryTradeRecord) -> bool:
        """Simulate order execution"""
        try:
            self.execution_count += 1
            
            # Simulate execution failure
            import random
            if random.random() < self.failure_rate:
                logger.warning(f"Simulated execution failure for order {order.trade_id}")
                return False
            
            # Simulate execution delay
            if self.execution_delay_ms > 0:
                import time
                time.sleep(self.execution_delay_ms / 1000.0)
            
            order.execute()
            logger.debug(f"Order executed (simulated): {order.trade_id}")
            return True
            
        except Exception as e:
            logger.error(f"Simulated execution error for order {order.trade_id}: {e}")
            return False
    
    def is_ready(self) -> bool:
        """Executor is always ready in simulation"""
        return True


class TradeManager:
    """
    Enhanced Trade Manager with comprehensive order management and validation
    """
    
    def __init__(self, config: TradingConfig, executor: Optional[TradeExecutor] = None):
        """Initialize TradeManager with configuration"""
        try:
            self.config = config
            self.expiry_minutes = config.expiry_minutes
            self.payout_rate = config.payout_rate
            
            # Trade execution
            self.executor = executor or SimulatedTradeExecutor()
            
            # Order tracking
            self.active_orders: Dict[str, BinaryTradeRecord] = {}
            self.completed_orders: Dict[str, BinaryTradeRecord] = {}
            self.failed_orders: Dict[str, BinaryTradeRecord] = {}
            
            # Signal tracking
            self.signal_history: List[TradeSignal] = []
            self.max_signal_history = 1000
            
            # Statistics
            self.statistics = TradeStatistics()
            
            # State tracking
            self.last_candle: Optional[Candle] = None
            self.current_signal: Optional[TradeSignal] = None
            
            logger.info(f"TradeManager initialized", extra={
                'expiry_minutes': self.expiry_minutes,
                'payout_rate': self.payout_rate,
                'executor_type': type(self.executor).__name__
            })
            
        except Exception as e:
            logger.error(f"Failed to initialize TradeManager: {e}")
            raise TradeManagerException(f"Initialization failed: {e}")