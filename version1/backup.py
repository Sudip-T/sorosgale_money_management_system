from typing import List, Dict, Optional, Tuple
from dataclasses import dataclass, field
from enum import Enum
import json
import logging
from datetime import datetime

# Configure logging
logging.basicConfig(level=logging.INFO, format='%(asctime)s - %(levelname)s - %(message)s')
logger = logging.getLogger(__name__)


class TradeResult(Enum):
    """Enum for trade results"""
    WIN = "win"
    LOSS = "loss"


@dataclass
class TradeRecord:
    """Data class to store individual trade information"""
    sequence_id: int
    trade_number: int
    soros_level: int
    amount: float
    result: TradeResult
    profit_loss: float
    timestamp: datetime = field(default_factory=datetime.now)
    balance_before: float = 0.0
    balance_after: float = 0.0


@dataclass
class SequenceRecord:
    """Data class to store sequence information"""
    sequence_id: int
    trades: List[TradeRecord] = field(default_factory=list)
    total_profit_loss: float = 0.0
    completed: bool = False
    target_achieved: bool = False


class SorosGaleCalculator:
    """Core calculation engine for SorosGale system"""
    
    def __init__(self, payout_rate: float):
        """
        Initialize the calculator
        
        Args:
            payout_rate: The profit percentage when winning (e.g., 0.8 for 80%)
        """
        if not 0 < payout_rate <= 1:
            raise ValueError("Payout rate must be between 0 and 1")
        self.payout_rate = payout_rate
    
    def calculate_first_hand(self, balance: float, first_hand_percentage: float) -> float:
        """
        Calculate the first hand trade amount
        
        Args:
            balance: Current account balance
            first_hand_percentage: Percentage of balance for first trade (e.g., 0.03 for 3%)
            
        Returns:
            First hand trade amount
        """
        return balance * first_hand_percentage
    
    def calculate_target_profit(self, initial_balance: float, target_percentage: float) -> float:
        """
        Calculate target profit for the sequence
        
        Args:
            initial_balance: Balance at start of sequence
            target_percentage: Target profit percentage (e.g., 0.03 for 3%)
            
        Returns:
            Target profit amount
        """
        return initial_balance * target_percentage
    
    def calculate_next_trade_amount(self, loss_accumulated: float, target_profit: float) -> float:
        """
        Calculate the next trade amount using SorosGale formula
        
        Args:
            loss_accumulated: Total losses in current sequence
            target_profit: Target profit for the sequence
            
        Returns:
            Next trade amount
        """
        return (loss_accumulated + target_profit) / self.payout_rate
    
    def calculate_profit_from_win(self, trade_amount: float) -> float:
        """
        Calculate profit from a winning trade
        
        Args:
            trade_amount: Amount of the trade
            
        Returns:
            Profit amount
        """
        return trade_amount * self.payout_rate


class RiskManager:
    """Risk management component"""
    
    def __init__(self, max_soros_levels: int, max_balance_risk: float = 0.5):
        """
        Initialize risk manager
        
        Args:
            max_soros_levels: Maximum number of Soros levels allowed
            max_balance_risk: Maximum percentage of balance that can be risked
        """
        self.max_soros_levels = max_soros_levels
        self.max_balance_risk = max_balance_risk
    
    def is_trade_allowed(self, trade_amount: float, current_balance: float, 
                        current_soros_level: int) -> Tuple[bool, str]:
        """
        Check if a trade is allowed based on risk parameters
        
        Args:
            trade_amount: Proposed trade amount
            current_balance: Current account balance
            current_soros_level: Current Soros level
            
        Returns:
            Tuple of (is_allowed, reason)
        """
        # Check Soros level limit
        if current_soros_level > self.max_soros_levels:
            return False, f"Exceeded maximum Soros levels ({self.max_soros_levels})"
        
        # Check balance risk limit
        risk_percentage = trade_amount / current_balance
        if risk_percentage > self.max_balance_risk:
            return False, f"Trade amount exceeds maximum balance risk ({self.max_balance_risk*100}%)"
        
        # Check if balance is sufficient
        if trade_amount > current_balance:
            return False, "Insufficient balance for trade"
        
        return True, "Trade allowed"


class SequenceManager:
    """Manages trading sequences"""
    
    def __init__(self):
        self.current_sequence: Optional[SequenceRecord] = None
        self.sequences: List[SequenceRecord] = []
        self.sequence_counter = 0
    
    def start_new_sequence(self) -> SequenceRecord:
        """Start a new trading sequence"""
        self.sequence_counter += 1
        self.current_sequence = SequenceRecord(sequence_id=self.sequence_counter)
        self.sequences.append(self.current_sequence)
        logger.info(f"Started new sequence #{self.sequence_counter}")
        return self.current_sequence
    
    def add_trade_to_sequence(self, trade: TradeRecord):
        """Add a trade to the current sequence"""
        if not self.current_sequence:
            self.start_new_sequence()
        
        self.current_sequence.trades.append(trade)
        self.current_sequence.total_profit_loss += trade.profit_loss
    
    def complete_sequence(self, target_achieved: bool = False):
        """Complete the current sequence"""
        if self.current_sequence:
            self.current_sequence.completed = True
            self.current_sequence.target_achieved = target_achieved
            logger.info(f"Completed sequence #{self.current_sequence.sequence_id} - "
                       f"Target achieved: {target_achieved}")
    
    def get_sequence_stats(self, sequence_id: int) -> Optional[Dict]:
        """Get statistics for a specific sequence"""
        sequence = next((seq for seq in self.sequences if seq.sequence_id == sequence_id), None)
        if not sequence:
            return None
        
        return {
            'sequence_id': sequence.sequence_id,
            'total_trades': len(sequence.trades),
            'total_profit_loss': sequence.total_profit_loss,
            'completed': sequence.completed,
            'target_achieved': sequence.target_achieved,
            'trades': [
                {
                    'trade_number': trade.trade_number,
                    'soros_level': trade.soros_level,
                    'amount': trade.amount,
                    'result': trade.result.value,
                    'profit_loss': trade.profit_loss
                }
                for trade in sequence.trades
            ]
        }


class SorosGaleSystem:
    """Main SorosGale Management System"""
    
    def __init__(self, initial_balance: float, first_hand_percentage: float,
                 target_profit_percentage: float, payout_rate: float,
                 max_soros_levels: int = 2, max_balance_risk: float = 0.5):
        """
        Initialize the SorosGale system
        
        Args:
            initial_balance: Starting account balance
            first_hand_percentage: Percentage of balance for first trade
            target_profit_percentage: Target profit percentage per sequence
            payout_rate: Profit rate for winning trades
            max_soros_levels: Maximum Soros levels allowed
            max_balance_risk: Maximum balance risk percentage
        """
        # System parameters
        self.initial_balance = initial_balance
        self.current_balance = initial_balance
        self.first_hand_percentage = first_hand_percentage
        self.target_profit_percentage = target_profit_percentage
        
        # Initialize components
        self.calculator = SorosGaleCalculator(payout_rate)
        self.risk_manager = RiskManager(max_soros_levels, max_balance_risk)
        self.sequence_manager = SequenceManager()
        
        # Current sequence state
        self.current_soros_level = 0
        self.loss_accumulated = 0.0
        self.trade_counter = 0
        
        logger.info(f"SorosGale System initialized with balance: ${initial_balance}")
    
    def get_next_trade_amount(self) -> Tuple[float, bool, str]:
        """
        Get the next trade amount
        
        Returns:
            Tuple of (trade_amount, is_allowed, message)
        """
        if self.current_soros_level == 0:
            # First hand
            trade_amount = self.calculator.calculate_first_hand(
                self.current_balance, self.first_hand_percentage
            )
        else:
            # Subsequent trades
            target_profit = self.calculator.calculate_target_profit(
                self.initial_balance, self.target_profit_percentage
            )
            trade_amount = self.calculator.calculate_next_trade_amount(
                self.loss_accumulated, target_profit
            )
        
        # Check if trade is allowed
        is_allowed, message = self.risk_manager.is_trade_allowed(
            trade_amount, self.current_balance, self.current_soros_level
        )
        
        return trade_amount, is_allowed, message
    
    def execute_trade(self, result: TradeResult) -> TradeRecord:
        """
        Execute a trade and update system state
        
        Args:
            result: The result of the trade (WIN or LOSS)
            
        Returns:
            TradeRecord of the executed trade
        """
        # Get trade amount
        trade_amount, is_allowed, message = self.get_next_trade_amount()
        
        if not is_allowed:
            raise ValueError(f"Trade not allowed: {message}")
        
        # Create trade record
        self.trade_counter += 1
        balance_before = self.current_balance
        
        # Calculate profit/loss
        if result == TradeResult.WIN:
            profit_loss = self.calculator.calculate_profit_from_win(trade_amount)
            self.current_balance += profit_loss
        else:
            profit_loss = -trade_amount
            self.current_balance += profit_loss
            self.loss_accumulated += trade_amount
        
        # Create trade record
        trade = TradeRecord(
            sequence_id=self.sequence_manager.sequence_counter or 1,
            trade_number=self.trade_counter,
            soros_level=self.current_soros_level,
            amount=trade_amount,
            result=result,
            profit_loss=profit_loss,
            balance_before=balance_before,
            balance_after=self.current_balance
        )
        
        # Add to sequence
        if not self.sequence_manager.current_sequence:
            self.sequence_manager.start_new_sequence()
        self.sequence_manager.add_trade_to_sequence(trade)
        
        # Update state based on result
        if result == TradeResult.WIN:
            # Check if target is achieved
            target_profit = self.calculator.calculate_target_profit(
                self.initial_balance, self.target_profit_percentage
            )
            
            net_sequence_profit = profit_loss - self.loss_accumulated
            if net_sequence_profit >= target_profit:
                # Target achieved, reset sequence
                self.sequence_manager.complete_sequence(target_achieved=True)
                self._reset_sequence()
                logger.info(f"Target achieved! Net profit: ${net_sequence_profit:.2f}")
            else:
                # Continue sequence but reset Soros level
                self.current_soros_level = 0
        else:
            # Loss - increase Soros level
            self.current_soros_level += 1
        
        logger.info(f"Trade executed: {result.value} - Amount: ${trade_amount:.2f} - "
                   f"P&L: ${profit_loss:.2f} - Balance: ${self.current_balance:.2f}")
        
        return trade
    
    def _reset_sequence(self):
        """Reset sequence state variables"""
        self.current_soros_level = 0
        self.loss_accumulated = 0.0
        self.initial_balance = self.current_balance  # Update initial balance
    
    def get_system_stats(self) -> Dict:
        """Get comprehensive system statistics"""
        total_trades = sum(len(seq.trades) for seq in self.sequence_manager.sequences)
        completed_sequences = sum(1 for seq in self.sequence_manager.sequences if seq.completed)
        successful_sequences = sum(1 for seq in self.sequence_manager.sequences if seq.target_achieved)
        
        total_profit_loss = self.current_balance - self.initial_balance
        
        return {
            'current_balance': self.current_balance,
            'initial_balance': self.initial_balance,
            'total_profit_loss': total_profit_loss,
            'total_trades': total_trades,
            'total_sequences': len(self.sequence_manager.sequences),
            'completed_sequences': completed_sequences,
            'successful_sequences': successful_sequences,
            'success_rate': (successful_sequences / completed_sequences * 100) if completed_sequences > 0 else 0,
            'current_soros_level': self.current_soros_level,
            'loss_accumulated': self.loss_accumulated
        }
    
    def export_data(self, filename: str):
        """Export system data to JSON file"""
        data = {
            'system_stats': self.get_system_stats(),
            'sequences': [
                self.sequence_manager.get_sequence_stats(seq.sequence_id)
                for seq in self.sequence_manager.sequences
            ]
        }
        
        with open(filename, 'w') as f:
            json.dump(data, f, indent=2, default=str)
        
        logger.info(f"Data exported to {filename}")


def demo_sorosgale_system():
    """Demonstrate the SorosGale system with example trades"""
    print("=== SorosGale Management System Demo ===\n")
    
    # Initialize system
    system = SorosGaleSystem(
        initial_balance=1000,
        first_hand_percentage=0.03,  # 3%
        target_profit_percentage=0.03,  # 3%
        payout_rate=0.8,  # 80%
        max_soros_levels=2
    )
    
    # Simulate a sequence with losses followed by a win
    print("Simulating a losing sequence followed by a win:")
    print("-" * 50)
    
    # Trade 1: Loss
    trade1 = system.execute_trade(TradeResult.LOSS)
    print(f"Trade 1: ${trade1.amount:.2f} - {trade1.result.value} - Balance: ${system.current_balance:.2f}")
    
    # Trade 2: Loss
    trade2 = system.execute_trade(TradeResult.LOSS)
    print(f"Trade 2: ${trade2.amount:.2f} - {trade2.result.value} - Balance: ${system.current_balance:.2f}")
    
    # Trade 3: Win
    trade3 = system.execute_trade(TradeResult.WIN)
    print(f"Trade 3: ${trade3.amount:.2f} - {trade3.result.value} - Balance: ${system.current_balance:.2f}")
    
    print("\n" + "=" * 50)
    print("System Statistics:")
    stats = system.get_system_stats()
    for key, value in stats.items():
        print(f"{key}: {value}")
    
    # Export data
    system.export_data("sorosgale_demo_data.json")
    print("\nDemo completed. Data exported to 'sorosgale_demo_data.json'")


if __name__ == "__main__":
    demo_sorosgale_system()