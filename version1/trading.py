import logging
from typing import Optional, Dict, List
from datetime import datetime
from version1.models import *

logger = logging.getLogger(__name__)


class TradeManager:   
    def __init__(self, payout_rate:int=85, expiry_minutes: int = 1):
        self.expiry_minutes = expiry_minutes
        self.payout_rate = payout_rate
        self.last_candle: Optional[Candle] = None
        self.current_signal: Optional[TradeSignal] = None
        
        # Trade tracking
        self.orders_created = 0
        self.active_orders: List[BinaryTradeRecord] = None
        self.completed_orders: List[BinaryTradeRecord] = []

        # Track pending orders for result checking
        self.pending_orders: List[BinaryTradeRecord] = []
        
        # Signal history
        self.signal_history: List[TradeSignal] = []
        self.max_signal_history = 100
        
        logger.info(f"TradeManager initialized: Expiry={expiry_minutes}min")
    

    def create_trade_order(self, seq_id: int, bet_amt: float, 
                          signal: TradeSignal = None) -> Optional[BinaryTradeRecord]:
        
        if signal is None or signal.signal_type == SignalType.NONE:
            logger.warning("Cannot create trade order: No valid signal available")
            return None
        
        # Calculate expiry time
        expiry_time = datetime.now()
        expiry_time = expiry_time.replace(second=0, microsecond=0)  # Round to minute
        from datetime import timedelta
        expiry_time += timedelta(minutes=self.expiry_minutes)
        
        # Create trade record
        order = BinaryTradeRecord(
            sequence_id=seq_id,
            amount=bet_amt,
            direction=signal.signal_type,
            expiry_time=self.expiry_minutes,
        )

        return order
    
    def execute_order(self, order: BinaryTradeRecord) -> bool:
        if order.is_executed:
            logger.warning(f"Order already executed: Seq#{order.sequence_id}")
            return False
        
        # In real implementation, this would send order to broker, For now, marked as executed

        order.is_executed = True
        self.active_orders = order
        self.orders_created += 1
        
        logger.info(f"Order Executed: Seq#{order.sequence_id} | {order.direction.name} | "
                    f"${order.amount:.2f}")
        
        return True
    
    def process_trade_outcome(self, order: BinaryTradeRecord, candle=Candle) -> BinaryTradeRecord:
        candle = Candle.from_row(candle)
        outcome = candle.check_signal_outcome(order.direction)
        order.is_completed = True
        if outcome == TradeOutcome.WIN:
            order.outcome = TradeOutcome.WIN
            order.net_pl = order.amount * self.payout_rate/100
        elif outcome == TradeOutcome.LOSS:
            order.outcome = TradeOutcome.LOSS
            order.net_pl -= order.amount
        else:
            order.outcome = TradeOutcome.BREAK_EVEN
            order.net_pl = 0.0

        return order
    
    def check_expired_orders(self) -> List[TradeOrder]:
        """
        Check for expired orders that need results
        
        Returns:
            List of expired orders
        """
        now = datetime.now()
        expired_orders = []
        
        for order in self.active_orders[:]:  # Copy list to avoid modification during iteration
            if order.is_executed and now >= order.expiry_time and not order.is_completed:
                expired_orders.append(order)
        
        return expired_orders
    
    def get_active_orders_count(self) -> int:
        """Get count of active orders"""
        return len(self.active_orders)
    
    def get_pending_orders(self) -> List[TradeOrder]:
        """Get orders that are executed but not completed"""
        return [order for order in self.active_orders 
                if order.is_executed and not order.is_completed]
    
    def get_signal_statistics(self) -> Dict:
        """Get statistics about signal generation"""
        if not self.signal_history:
            return {
                'total_signals': 0,
                'call_signals': 0,
                'put_signals': 0,
                'call_percentage': 0.0,
                'put_percentage': 0.0,
                'average_confidence': 0.0
            }
        
        call_count = sum(1 for s in self.signal_history if s.signal_type == SignalType.CALL)
        put_count = sum(1 for s in self.signal_history if s.signal_type == SignalType.PUT)
        total_signals = len(self.signal_history)
        avg_confidence = sum(s.confidence for s in self.signal_history) / total_signals
        
        return {
            'total_signals': total_signals,
            'call_signals': call_count,
            'put_signals': put_count,
            'call_percentage': (call_count / total_signals) * 100,
            'put_percentage': (put_count / total_signals) * 100,
            'average_confidence': avg_confidence
        }
    
    def get_trade_statistics(self) -> Dict:
        """Get statistics about completed trades"""
        if not self.completed_orders:
            return {
                'total_trades': 0,
                'winning_trades': 0,
                'losing_trades': 0,
                'win_rate': 0.0,
                'total_volume': 0.0,
                'total_payout': 0.0,
                'net_result': 0.0
            }
        
        total_trades = len(self.completed_orders)
        winning_trades = sum(1 for order in self.completed_orders if order.result)
        losing_trades = total_trades - winning_trades
        win_rate = (winning_trades / total_trades) * 100
        
        total_volume = sum(order.amount for order in self.completed_orders)
        total_payout = sum(order.actual_payout for order in self.completed_orders)
        net_result = total_payout - total_volume
        
        return {
            'total_trades': total_trades,
            'winning_trades': winning_trades,
            'losing_trades': losing_trades,
            'win_rate': win_rate,
            'total_volume': total_volume,
            'total_payout': total_payout,
            'net_result': net_result
        }