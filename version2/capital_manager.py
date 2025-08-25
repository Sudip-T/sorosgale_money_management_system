"""
Improved SorosCapitalManager with comprehensive error handling, validation, and risk controls
"""
import logging
from typing import Dict, List, Optional, Tuple
from datetime import datetime, timedelta
from abc import ABC, abstractmethod

from version2.models import (
    SequenceRecord, BinaryTradeRecord, TradeOutcome, SequenceState,
    TradingConfig, ValidationError, TradingException, SystemMetrics,
    validate_positive_float, validate_percentage
)

logger = logging.getLogger(__name__)


class CapitalManagerException(TradingException):
    """Exception specific to capital management"""
    pass


class InsufficientBalanceError(CapitalManagerException):
    """Raised when insufficient balance for trade"""
    pass


class RiskLimitExceededError(CapitalManagerException):
    """Raised when risk limits are exceeded"""
    pass


class CircuitBreaker:
    """Circuit breaker to prevent excessive losses"""
    
    def __init__(self, max_consecutive_losses: int = 5, 
                 reset_time_minutes: int = 60):
        self.max_consecutive_losses = max_consecutive_losses
        self.reset_time_minutes = reset_time_minutes
        self.consecutive_losses = 0
        self.is_open = False
        self.last_loss_time: Optional[datetime] = None
        
    def record_trade_result(self, is_win: bool) -> None:
        """Record trade result and update circuit breaker state"""
        current_time = datetime.now()
        
        if is_win:
            self.consecutive_losses = 0
            self.is_open = False
            self.last_loss_time = None
            logger.debug("Circuit breaker reset due to winning trade")
        else:
            self.consecutive_losses += 1
            self.last_loss_time = current_time
            
            if self.consecutive_losses >= self.max_consecutive_losses:
                self.is_open = True
                logger.warning(f"Circuit breaker opened after {self.consecutive_losses} consecutive losses")
    
    def can_trade(self) -> bool:
        """Check if trading is allowed"""
        if not self.is_open:
            return True
        
        # Check if enough time has passed to reset
        if self.last_loss_time:
            time_since_loss = datetime.now() - self.last_loss_time
            if time_since_loss.total_seconds() >= self.reset_time_minutes * 60:
                self.is_open = False
                self.consecutive_losses = 0
                logger.info("Circuit breaker automatically reset after cooldown period")
                return True
        
        return False
    
    def force_reset(self) -> None:
        """Manually reset circuit breaker"""
        self.is_open = False
        self.consecutive_losses = 0
        self.last_loss_time = None
        logger.info("Circuit breaker manually reset")


class RiskManager:
    """Risk management component"""
    
    def __init__(self, config: TradingConfig, initial_balance: float):
        self.config = config
        self.initial_balance = initial_balance
        self.daily_pnl = 0.0
        self.max_daily_loss = initial_balance * (config.max_daily_loss_pct / 100)
        self.current_day = datetime.now().date()
        
    def can_place_trade(self, trade_amount: float, current_balance: float) -> Tuple[bool, str]:
        """Check if trade can be placed based on risk limits"""
        try:
            # Check if new day (reset daily P&L)
            today = datetime.now().date()
            if today != self.current_day:
                self.daily_pnl = 0.0
                self.current_day = today
                logger.info("Daily P&L reset for new trading day")
            
            # Check daily loss limit
            if self.daily_pnl < -self.max_daily_loss:
                return False, f"Daily loss limit exceeded: ${abs(self.daily_pnl):.2f} > ${self.max_daily_loss:.2f}"
            
            # Check if trade amount exceeds balance
            if trade_amount > current_balance:
                return False, f"Trade amount ${trade_amount:.2f} exceeds balance ${current_balance:.2f}"
            
            # Check maximum position size (e.g., no more than 10% of balance per trade)
            max_position_size = current_balance * 0.1
            if trade_amount > max_position_size:
                return False, f"Trade amount ${trade_amount:.2f} exceeds max position size ${max_position_size:.2f}"
            
            return True, "Risk check passed"
            
        except Exception as e:
            logger.error(f"Error in risk check: {e}")
            return False, f"Risk check error: {e}"
    
    def update_daily_pnl(self, trade_pnl: float) -> None:
        """Update daily P&L"""
        self.daily_pnl += trade_pnl
        logger.debug(f"Daily P&L updated: {self.daily_pnl:.2f}")
    
    def get_risk_status(self) -> Dict:
        """Get current risk status"""
        return {
            'daily_pnl': self.daily_pnl,
            'max_daily_loss': self.max_daily_loss,
            'daily_loss_used_pct': abs(self.daily_pnl / self.max_daily_loss * 100) if self.daily_pnl < 0 else 0,
            'current_day': self.current_day.isoformat()
        }


class CapitalManager(ABC):
    """Abstract base class for capital management strategies"""
    
    @abstractmethod
    def can_start_new_sequence(self) -> bool:
        """Check if new sequence can be started"""
        pass
    
    @abstractmethod
    def start_new_sequence(self) -> Optional[int]:
        """Start new trading sequence"""
        pass
    
    @abstractmethod
    def get_trade_amount(self, sequence_id: int) -> Optional[float]:
        """Get trade amount for sequence"""
        pass
    
    @abstractmethod
    def record_trade_result(self, trade: BinaryTradeRecord) -> Dict:
        """Record trade result and update balances"""
        pass


class SorosCapitalManager(CapitalManager):
    """
    Enhanced SorosGale Money Management System with comprehensive risk controls
    """
    
    def __init__(self, config: TradingConfig):
        """Initialize with configuration object"""
        try:
            self.config = config
            self.initial_balance = config.initial_balance
            self.current_balance = config.initial_balance
            
            # Sequence management
            self.sequences: Dict[int, SequenceRecord] = {}
            self._sequence_id_counter = 0
            
            # Risk management components
            self.circuit_breaker = CircuitBreaker(
                max_consecutive_losses=config.max_consecutive_losses
            )
            self.risk_manager = RiskManager(config, config.initial_balance)
            
            # System metrics
            self.metrics = SystemMetrics(start_time=datetime.now())
            
            # Statistics tracking
            self.total_trades = 0
            self.winning_trades = 0
            self.total_profit = 0.0
            self.sequences_completed = 0
            self.sequences_stopped = 0
            
            # Balance tracking for drawdown calculation
            self.peak_balance = config.initial_balance
            self.max_drawdown = 0.0
            
            logger.info(f"SorosCapitalManager initialized", extra={
                'initial_balance': self.initial_balance,
                'soros_0_pct': config.soros_0_pct,
                'target_profit_pct': config.target_profit_pct,
                'max_levels': config.max_soros_levels,
                'max_sequences': config.max_simultaneous_sequences
            })
            
        except Exception as e:
            logger.error(f"Failed to initialize SorosCapitalManager: {e}")
            raise CapitalManagerException(f"Initialization failed: {e}")
    
    def _update_drawdown(self) -> None:
        """Update drawdown statistics"""
        if self.current_balance > self.peak_balance:
            self.peak_balance = self.current_balance
        
        current_drawdown = (self.peak_balance - self.current_balance) / self.peak_balance * 100
        self.max_drawdown = max(self.max_drawdown, current_drawdown)
    
    def get_soros_0_amount(self) -> float:
        """Calculate first hand trade amount based on current balance"""
        try:
            amount = self.current_balance * (self.config.soros_0_pct / 100)
            return round(amount, 2)
        except Exception as e:
            logger.error(f"Error calculating Soros 0 amount: {e}")
            raise CapitalManagerException(f"Failed to calculate Soros 0 amount: {e}")
    
    def get_target_profit_amount(self) -> float:
        """Calculate target profit amount based on initial balance"""
        try:
            amount = self.initial_balance * (self.config.target_profit_pct / 100)
            return round(amount, 2)
        except Exception as e:
            logger.error(f"Error calculating target profit: {e}")
            raise CapitalManagerException(f"Failed to calculate target profit: {e}")
    
    def calculate_next_trade_size(self, loss_accumulated: float) -> float:
        """Calculate next trade size using Soros formula"""
        try:
            payout_rate = self.config.payout_rate / 100 if self.config.payout_rate >= 1 else self.config.payout_rate
            target_profit = self.get_target_profit_amount()
            
            next_size = (loss_accumulated + target_profit) / payout_rate
            return round(next_size, 2)
            
        except Exception as e:
            logger.error(f"Error calculating next trade size: {e}")
            raise CapitalManagerException(f"Failed to calculate trade size: {e}")
    
    def can_start_new_sequence(self) -> bool:
        """Check if we can start a new sequence"""
        try:
            # Check circuit breaker
            if not self.circuit_breaker.can_trade():
                logger.warning("Cannot start sequence: Circuit breaker is open")
                return False
            
            # Check active sequence limit
            active_sequences = len(self.get_active_sequences())
            if active_sequences >= self.config.max_simultaneous_sequences:
                logger.debug(f"Cannot start sequence: Max sequences reached ({active_sequences})")
                return False
            
            # Check if we have enough balance for Soros 0
            soros_0_amount = self.get_soros_0_amount()
            can_trade, reason = self.risk_manager.can_place_trade(soros_0_amount, self.current_balance)
            
            if not can_trade:
                logger.warning(f"Cannot start sequence: {reason}")
                return False
            
            return True
            
        except Exception as e:
            logger.error(f"Error checking if new sequence can be started: {e}")
            return False
    
    def get_active_sequences(self) -> List[SequenceRecord]:
        """Get all currently active sequences"""
        return [seq for seq in self.sequences.values() if seq.is_active]
    
    def get_sequence(self, sequence_id: int) -> Optional[SequenceRecord]:
        """Get sequence by ID"""
        return self.sequences.get(sequence_id)
    
    def start_new_sequence(self) -> Optional[int]:
        """Start a new trading sequence"""
        try:
            if not self.can_start_new_sequence():
                logger.warning("Cannot start new sequence: Conditions not met")
                return None
            
            # Check if we already have an active sequence (for single sequence mode)
            active_sequences = self.get_active_sequences()
            if active_sequences and self.config.max_simultaneous_sequences == 1:
                logger.debug("Returning existing active sequence")
                return active_sequences[0].sequence_id
            
            # Create new sequence
            self._sequence_id_counter += 1
            sequence_id = self._sequence_id_counter
            
            sequence = SequenceRecord(
                sequence_id=sequence_id,
                current_level=0,
                target_profit=self.get_target_profit_amount(),
                max_loss_limit=self.current_balance * 0.5  # Don't risk more than 50% of balance
            )
            
            sequence.activate()
            self.sequences[sequence_id] = sequence
            self.metrics.total_sequences += 1
            self.metrics.active_sequences += 1
            
            logger.info(f"New sequence started: SQ-{sequence_id}", extra={
                'sequence_id': sequence_id,
                'target_profit': sequence.target_profit,
                'soros_0_amount': self.get_soros_0_amount()
            })
            
            return sequence_id
            
        except Exception as e:
            logger.error(f"Failed to start new sequence: {e}")
            return None
    
    def get_trade_amount(self, sequence_id: int) -> Optional[float]:
        """Get trade amount for given sequence"""
        try:
            sequence = self.get_sequence(sequence_id)
            if not sequence:
                logger.error(f"Sequence #{sequence_id} not found")
                return None
            
            if not sequence.is_active:
                logger.warning(f"Sequence #{sequence_id} is not active")
                return None
            
            # Calculate trade amount based on current level
            if sequence.current_level == 0:
                # First hand (Soros 0)
                amount = self.get_soros_0_amount()
            else:
                # Progressive levels (Soros 1, 2, etc.)
                amount = self.calculate_next_trade_size(sequence.loss_accumulated)
            
            # Validate against risk limits
            can_trade, reason = self.risk_manager.can_place_trade(amount, self.current_balance)
            if not can_trade:
                logger.warning(f"Trade amount validation failed for sequence #{sequence_id}: {reason}")
                self._stop_sequence(sequence_id, f"Risk limit exceeded: {reason}")
                return None
            
            # Check against sequence loss limit
            if sequence.loss_accumulated + amount > sequence.max_loss_limit:
                logger.warning(f"Sequence #{sequence_id} would exceed loss limit")
                self._stop_sequence(sequence_id, "Sequence loss limit would be exceeded")
                return None
            
            sequence.last_trade_amount = amount
            
            logger.debug(f"Trade amount calculated for sequence #{sequence_id}: ${amount:.2f}", extra={
                'sequence_id': sequence_id,
                'level': sequence.current_level,
                'amount': amount,
                'loss_accumulated': sequence.loss_accumulated
            })
            
            return amount
            
        except Exception as e:
            logger.error(f"Error calculating trade amount for sequence #{sequence_id}: {e}")
            return None
    
    def record_trade_result(self, trade: BinaryTradeRecord) -> Dict:
        """Record trade result and update system state"""
        try:
            sequence = self.get_sequence(trade.sequence_id)
            if not sequence:
                raise CapitalManagerException(f"Sequence #{trade.sequence_id} not found")
            
            if not sequence.is_active:
                raise CapitalManagerException(f"Sequence #{trade.sequence_id} is not active")
            
            # Add trade to sequence
            sequence.add_trade(trade)
            
            # Update system statistics
            self.total_trades += 1
            self.metrics.update(trade)
            
            # Create result summary
            result = {
                'sequence_id': trade.sequence_id,
                'outcome': trade.outcome.value,
                'net_pl': trade.net_pl,
                'sequence_completed': False,
                'sequence_stopped': False,
                'balance_before': self.current_balance,
                'balance_after': 0.0
            }
            
            # Process based on outcome
            if trade.outcome == TradeOutcome.WIN:
                self._process_winning_trade(trade, sequence, result)
            elif trade.outcome == TradeOutcome.LOSS:
                self._process_losing_trade(trade, sequence, result)
            else:  # BREAK_EVEN
                self._process_breakeven_trade(trade, sequence, result)
            
            # Update circuit breaker
            self.circuit_breaker.record_trade_result(trade.outcome == TradeOutcome.WIN)
            
            # Update risk manager
            self.risk_manager.update_daily_pnl(trade.net_pl)
            
            # Update drawdown
            self._update_drawdown()
            
            result['balance_after'] = self.current_balance
            
            logger.info(f"Trade result recorded", extra={
                'trade_id': trade.trade_id,
                'sequence_id': trade.sequence_id,
                'outcome': trade.outcome.value,
                'net_pl': trade.net_pl,
                'new_balance': self.current_balance
            })
            
            return result
            
        except Exception as e:
            logger.error(f"Error recording trade result: {e}")
            raise CapitalManagerException(f"Failed to record trade result: {e}")
    
    def _process_winning_trade(self, trade: BinaryTradeRecord, 
                              sequence: SequenceRecord, result: Dict) -> None:
        """Process winning trade"""
        # Add profit to balance
        self.current_balance += trade.net_pl
        self.total_profit += trade.net_pl
        self.winning_trades += 1
        
        # Sequence completed successfully
        net_sequence_profit = trade.net_pl - sequence.loss_accumulated
        result['sequence_completed'] = True
        result['net_sequence_profit'] = net_sequence_profit
        
        # Update metrics
        self.metrics.active_sequences -= 1
        self.metrics.completed_sequences += 1
        self.sequences_completed += 1
        
        logger.info(f"Winning trade - Sequence #{sequence.sequence_id} completed", extra={
            'net_sequence_profit': net_sequence_profit,
            'total_trades_in_sequence': sequence.total_trades
        })
    
    def _process_losing_trade(self, trade: BinaryTradeRecord, 
                             sequence: SequenceRecord, result: Dict) -> None:
        """Process losing trade"""
        # Deduct loss from balance
        self.current_balance -= trade.amount
        
        # Check if we've reached max Soros levels
        if sequence.current_level > self.config.max_soros_levels:
            self._stop_sequence(trade.sequence_id, "Maximum Soros levels reached")
            result['sequence_stopped'] = True
            result['stop_reason'] = "Maximum levels reached"
    
    def _process_breakeven_trade(self, trade: BinaryTradeRecord, 
                                sequence: SequenceRecord, result: Dict) -> None:
        """Process break-even trade"""
        # No balance change for break-even
        logger.info(f"Break-even trade in sequence #{sequence.sequence_id}")
    
    def _stop_sequence(self, sequence_id: int, reason: str) -> None:
        """Stop a sequence (internal method)"""
        try:
            sequence = self.get_sequence(sequence_id)
            if sequence and sequence.is_active:
                sequence.stop(reason)
                self.metrics.active_sequences -= 1
                self.metrics.stopped_sequences += 1
                self.sequences_stopped += 1
                
                logger.warning(f"Sequence #{sequence_id} stopped: {reason}")
                
        except Exception as e:
            logger.error(f"Error stopping sequence #{sequence_id}: {e}")
    
    def force_stop_sequence(self, sequence_id: int) -> bool:
        """Manually stop a sequence"""
        try:
            sequence = self.get_sequence(sequence_id)
            if not sequence:
                logger.warning(f"Cannot stop sequence #{sequence_id}: Not found")
                return False
            
            if not sequence.is_active:
                logger.warning(f"Cannot stop sequence #{sequence_id}: Not active")
                return False
            
            self._stop_sequence(sequence_id, "Manual stop")
            return True
            
        except Exception as e:
            logger.error(f"Error force stopping sequence #{sequence_id}: {e}")
            return False
    
    def force_stop_all_sequences(self) -> int:
        """Stop all active sequences"""
        try:
            active_sequences = self.get_active_sequences()
            stopped_count = 0
            
            for sequence in active_sequences:
                if self.force_stop_sequence(sequence.sequence_id):
                    stopped_count += 1
            
            logger.info(f"Force stopped {stopped_count} sequences")
            return stopped_count
            
        except Exception as e:
            logger.error(f"Error stopping all sequences: {e}")
            return 0
    
    def reset_circuit_breaker(self) -> None:
        """Reset circuit breaker manually"""
        self.circuit_breaker.force_reset()
    
    def get_system_status(self) -> Dict:
        """Get comprehensive system status"""
        try:
            active_sequences = self.get_active_sequences()
            
            return {
                # Balance information
                'current_balance': round(self.current_balance, 2),
                'initial_balance': self.initial_balance,
                'total_profit': round(self.total_profit, 2),
                'profit_percentage': round((self.total_profit / self.initial_balance) * 100, 2),
                'peak_balance': round(self.peak_balance, 2),
                'max_drawdown_pct': round(self.max_drawdown, 2),
                
                # Sequence information
                'active_sequences': len(active_sequences),
                'total_sequences_created': len(self.sequences),
                'sequences_completed': self.sequences_completed,
                'sequences_stopped': self.sequences_stopped,
                
                # Trading statistics
                'total_trades': self.total_trades,
                'winning_trades': self.winning_trades,
                'win_rate': round((self.winning_trades / self.total_trades * 100) if self.total_trades > 0 else 0, 2),
                
                # System state
                'can_start_new_sequence': self.can_start_new_sequence(),
                'circuit_breaker_open': self.circuit_breaker.is_open,
                'consecutive_losses': self.circuit_breaker.consecutive_losses,
                
                # Configuration
                'soros_0_amount': self.get_soros_0_amount(),
                'target_profit_amount': self.get_target_profit_amount(),
                
                # Risk status
                'risk_status': self.risk_manager.get_risk_status(),
                
                # Active sequences details
                'active_sequence_details': [
                    {
                        'id': seq.sequence_id,
                        'level': seq.current_level,
                        'loss_accumulated': round(seq.loss_accumulated, 2),
                        'last_trade_amount': round(seq.last_trade_amount, 2),
                        'created_at': seq.created_at.isoformat(),
                        'total_trades': seq.total_trades,
                        'win_rate': round(seq.win_rate, 2)
                    } for seq in active_sequences
                ],
                
                # System metrics
                'metrics': self.metrics.to_dict(),
                
                # Timestamp
                'status_timestamp': datetime.now().isoformat()
            }
            
        except Exception as e:
            logger.error(f"Error getting system status: {e}")
            return {
                'error': str(e),
                'timestamp': datetime.now().isoformat()
            }
    
    def get_sequence_history(self, limit: int = 10) -> List[Dict]:
        """Get recent sequence history"""
        try:
            sequences = sorted(
                self.sequences.values(),
                key=lambda x: x.created_at,
                reverse=True
            )[:limit]
            
            return [seq.to_dict() for seq in sequences]
            
        except Exception as e:
            logger.error(f"Error getting sequence history: {e}")
            return []
    
    def validate_system_state(self) -> Tuple[bool, List[str]]:
        """Validate current system state for consistency"""
        issues = []
        
        try:
            # Check balance consistency
            if self.current_balance < 0:
                issues.append("Current balance is negative")
            
            # Check active sequences
            active_count = len([s for s in self.sequences.values() if s.is_active])
            if active_count != self.metrics.active_sequences:
                issues.append("Active sequence count mismatch")
            
            # Check sequence states
            for seq in self.sequences.values():
                if seq.is_active and seq.current_level > self.config.max_soros_levels:
                    issues.append(f"Sequence {seq.sequence_id} exceeds max levels but still active")
            
            # Check total trades
            sequence_trades = sum(seq.total_trades for seq in self.sequences.values())
            if sequence_trades != self.total_trades:
                issues.append("Total trades count mismatch")
            
            is_valid = len(issues) == 0
            
            if not is_valid:
                logger.warning(f"System validation failed: {issues}")
            
            return is_valid, issues
            
        except Exception as e:
            logger.error(f"Error validating system state: {e}")
            return False, [f"Validation error: {e}"]
    
    def export_state(self) -> Dict:
        """Export complete system state for backup/analysis"""
        try:
            return {
                'config': {
                    'initial_balance': self.config.initial_balance,
                    'soros_0_pct': self.config.soros_0_pct,
                    'target_profit_pct': self.config.target_profit_pct,
                    'payout_rate': self.config.payout_rate,
                    'max_soros_levels': self.config.max_soros_levels,
                    'max_simultaneous_sequences': self.config.max_simultaneous_sequences
                },
                'current_state': {
                    'current_balance': self.current_balance,
                    'peak_balance': self.peak_balance,
                    'max_drawdown': self.max_drawdown,
                    'total_profit': self.total_profit
                },
                'statistics': {
                    'total_trades': self.total_trades,
                    'winning_trades': self.winning_trades,
                    'sequences_completed': self.sequences_completed,
                    'sequences_stopped': self.sequences_stopped
                },
                'sequences': [seq.to_dict() for seq in self.sequences.values()],
                'metrics': self.metrics.to_dict(),
                'circuit_breaker': {
                    'consecutive_losses': self.circuit_breaker.consecutive_losses,
                    'is_open': self.circuit_breaker.is_open
                },
                'risk_status': self.risk_manager.get_risk_status(),
                'export_timestamp': datetime.now().isoformat()
            }
            
        except Exception as e:
            logger.error(f"Error exporting state: {e}")
            return {'error': str(e)}