import logging
from typing import Dict, List, Optional
from version1.models import SequenceRecord, BinaryTradeRecord, TradeOutcome


logger = logging.getLogger(__name__)


class SorosCapitalManager:
    """
    SorosGale Money Management System
    
    Combines Soros-style progressive betting with calculated trade sizes
    to recover losses while maintaining risk control.
    """
    
    def __init__(self, 
                 initial_balance: float,
                 soros_0_pct: float = 3.0,
                 target_profit_pct: float = 3.0,
                 payout_rate: float = 0.80,
                 max_soros_levels: int = 2,
                 max_simultaneous_sequences: int = 3):
        """
        Initialize SorosGale Money Management System
        
        Args:
            initial_balance: Starting account balance
            soros_0_pct: Percentage of balance for first trade (default 3%)
            target_profit_pct: Target profit percentage per sequence (default 3%)
            payout_rate: Profit rate on winning trades (default 80%)
            max_soros_levels: Maximum progression levels (default 2)
            max_simultaneous_sequences: Max concurrent sequences (default 3)
        """
        self.initial_balance = initial_balance
        self.current_balance = initial_balance
        self.soros_0_pct = soros_0_pct / 100.0
        self.target_profit_pct = target_profit_pct / 100.0
        self.payout_rate = payout_rate
        self.max_soros_levels = max_soros_levels
        self.max_simultaneous_sequences = max_simultaneous_sequences
        
        # Sequence management
        self.current_sequence: SequenceRecord = None
        self.sequence_counter = 0
        # self.sequences: List[SequenceRecord] = []
        

        # Sequence management
        self.sequences: Dict[int, SequenceRecord] = {}
        self._sequence_id = 0
        
        # Statistics
        self.total_trades = 0
        self.winning_trades = 0
        self.total_profit = 0.0
        self.sequences_completed = 0
        self.sequences_stopped = 0
        
        logger.info(f"SorosGale initialized: Balance=${initial_balance:.2f}, "
                    f"Soros0={soros_0_pct}%, Target={target_profit_pct}%, "
                    f"MaxLevels={max_soros_levels}")
        
    def get_soros_0_amount(self) -> float:
        """Calculate first hand trade amount based on current balance"""
        return self.current_balance * self.soros_0_pct
    
    def get_target_profit_amount(self) -> float:
        """Calculate target profit amount based on initial balance"""
        return self.initial_balance * self.target_profit_pct
    
    def calculate_next_trade_size(self, loss_accumulated: float) -> float:
        payout_rate = self.payout_rate if self.payout_rate < 1 else self.payout_rate/100
        target_profit = self.get_target_profit_amount()
        next_size = (loss_accumulated + target_profit) / payout_rate
        return round(next_size, 2)
    
    def can_start_new_sequence(self) -> bool:
        """Check if we can start a new sequence"""
        active_sequences = len([s for s in self.sequences.values() if s.is_active])
        return active_sequences < self.max_simultaneous_sequences
    
    def get_active_sequences(self) -> List[SequenceRecord]:
        """Get all currently active sequences"""
        return [s for s in self.sequences.values() if s.is_active]
    
    def start_new_sequence(self) -> Optional[int]:
        if not self.can_start_new_sequence():
            logger.warning("Cannot start new sequence: Maximum simultaneous sequences reached")
            return None
        
        soros_0_amount = self.get_soros_0_amount()
        if soros_0_amount > self.current_balance:
            logger.warning(f"Cannot start sequence: Soros 0: ${soros_0_amount:.2f} > Balance ${self.current_balance:.2f}")
            return None
        
        if self.get_active_sequences():
            return self.get_active_sequences()[0].sequence_id
        
        self._sequence_id += 1

        sequence = SequenceRecord(
            sequence_id=self._sequence_id,
            current_level=0,
            net_pl=0.0,
            is_active=True,
        )

        self.sequences[self._sequence_id] = sequence
        logger.info(f"Started new sequence SQ-{self._sequence_id}: First Bet Amt ${soros_0_amount:.2f}")
        
        return self._sequence_id
    
    def get_trade_amount(self, sequence_id: int) -> Optional[float]:
        if sequence_id not in self.sequences:
            logger.error(f"Sequence #{sequence_id} not found")
            return None
        
        sequence = self.sequences[sequence_id]
        if not sequence.is_active:
            logger.warning(f"Sequence #{sequence_id} is not active")
            return None
        
        # First hand
        if sequence.current_level == 0:
            amount = self.get_soros_0_amount()
        else:
            # Progressive levels (Soros 1, 2, etc.)
            amount = self.calculate_next_trade_size(sequence.loss_accumulated)
        
        # Check if we can afford this trade
        if amount > self.current_balance:
            logger.warning(f"Sequence #{sequence_id}: Trade amount ${amount:.2f} > Balance ${self.current_balance:.2f}")
            self._stop_sequence(sequence_id, "Insufficient balance")
            return None
        
        sequence.last_trade_amount = amount
        return amount
    
    def record_trade_result(self, order:BinaryTradeRecord) -> Dict:
        if order.sequence_id not in self.sequences:
            raise ValueError(f"Sequence #{order.sequence_id} not found")
        
        sequence = self.sequences[order.sequence_id]
        if not sequence.is_active:
            raise ValueError(f"Sequence #{order.sequence_id} is not active")
        
        # Update statistics
        self.total_trades += 1
        
        if order.outcome == TradeOutcome.WIN:
            # Calculate profit and update balance
            net_profit = order.net_pl - sequence.loss_accumulated
            
            self.current_balance += order.net_pl
            self.total_profit += net_profit
            self.winning_trades += 1
            
            # Sequence completed successfully
            sequence.is_active = False
            self.sequences_completed += 1
        else:
            # Loss: deduct from balance and update sequence
            self.current_balance -= order.amount
            sequence.loss_accumulated = round(sequence.loss_accumulated + order.amount, 2)
            sequence.current_level += 1
        
            # Check if we've reached max levels
            if sequence.current_level > self.max_soros_levels:
                self._stop_sequence(order.sequence_id, "Maximum Soros levels reached")
                # result['sequence_stopped'] = True
        
        # return result

    def _stop_sequence(self, sequence_id: int, reason: str):
        """Stop a sequence (internal method)"""
        if sequence_id in self.sequences:
            self.sequences[sequence_id].is_active = False
            self.sequences_stopped += 1
            logging.warning(f"Sequence #{sequence_id} STOPPED: {reason}")


    def force_stop_sequence(self, sequence_id: int):
        """Manually stop a sequence"""
        self._stop_sequence(sequence_id, "Manual stop")
    
    def force_stop_all_sequences(self):
        """Stop all active sequences"""
        for seq_id in list(self.sequences.keys()):
            if self.sequences[seq_id].is_active:
                self.force_stop_sequence(seq_id)
    
    def get_system_status(self) -> Dict:
        """Get comprehensive system status"""
        active_sequences = self.get_active_sequences()
        
        return {
            'current_balance': self.current_balance,
            'initial_balance': self.initial_balance,
            'total_profit': self.total_profit,
            'profit_percentage': (self.total_profit / self.initial_balance) * 100,
            'active_sequences': len(active_sequences),
            'total_sequences_created': len(self.sequences),
            'sequences_completed': self.sequences_completed,
            'sequences_stopped': self.sequences_stopped,
            'total_trades': self.total_trades,
            'winning_trades': self.winning_trades,
            'win_rate': (self.winning_trades / self.total_trades * 100) if self.total_trades > 0 else 0,
            'can_start_new_sequence': self.can_start_new_sequence(),
            'first_hand_amount': self.get_first_hand_amount(),
            'target_profit_amount': self.get_target_profit_amount(),
            'active_sequence_details': [
                {
                    'id': seq.sequence_id,
                    'level': seq.current_level,
                    'loss_accumulated': seq.loss_accumulated,
                    'last_trade_amount': seq.last_trade_amount
                } for seq in active_sequences
            ]
        }