import logging
import pandas as pd
from datetime import datetime
from version1.models import *
from version1.soroscapital import SorosCapitalManager
from version1.trading import TradeManager


# Setup logging
logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s - %(name)s - %(levelname)s - %(message)s'
)
logger = logging.getLogger(__name__)


class SorosGaleSystem:    
    def __init__(self, 
                 initial_balance: float = 1000.0,
                 soros_0_pct: float = 2.0,
                 target_profit_pct: float = 2.0,
                 payout_rate: float = 85,
                 max_soros_levels: int = 2,
                 max_simultaneous_sequences: int = 3,
                 expiry_minutes: int = 1,
                 simulation_mode: bool = True):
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
        # Initialize subsystems
        self.capital_manager = SorosCapitalManager(
            initial_balance=initial_balance,
            soros_0_pct=soros_0_pct,
            target_profit_pct=target_profit_pct,
            payout_rate=payout_rate,
            max_soros_levels=max_soros_levels,
            max_simultaneous_sequences=max_simultaneous_sequences
        )

        self.trade_manager = TradeManager(payout_rate=payout_rate, expiry_minutes=expiry_minutes)
        
        # Current sequence state
        self.current_soros_level = 0
        self.loss_accumulated = 0.0
        self.trade_counter = 0
        
        logger.info(f"SorosGale System initialized with balance: ${initial_balance}")


    def load_csv_data(self, csv_file_path='candles.csv'):
        try:
            # Load CSV data
            self.df = pd.read_csv(csv_file_path)
            
            # Validate required columns
            required_columns = ['datetime', 'open', 'close', 'low', 'high']
            missing_columns = [col for col in required_columns if col not in self.df.columns]
            
            if missing_columns:
                raise ValueError(f"Missing required columns: {missing_columns}")
            
            # Convert datetime column
            self.df['datetime'] = pd.to_datetime(self.df['datetime'])
            
            # Sort by datetime to ensure chronological order
            self.df = self.df.sort_values('datetime').reset_index(drop=True)
            
        except Exception as e:
            self.df = None
            raise Exception(f"Failed to load CSV data: {e}")

    def start(self):
        self.is_running = True
        self.start_time = datetime.now()
        
        try:
            self.load_csv_data()

            for i in range(1, len(self.df)-1):
                if not self.is_running:
                    break

                candle = Candle.from_row(self.df.iloc[i-1])
                signal = candle._generate_signal()

                if signal.signal_type == SignalType.NONE:
                    continue

                sequence_id = self.capital_manager.start_new_sequence()
                bet_amount = self.capital_manager.get_trade_amount(sequence_id)
                
                if not sequence_id or not bet_amount:
                    logging.warning("Cannot create trade: No available sequences or insufficient balance")
                    return False

                order = self.trade_manager.create_trade_order(sequence_id, bet_amount, signal)
                if self.trade_manager.execute_order(order):
                    _result = self.trade_manager.process_trade_outcome(order, self.df.iloc[i])
                    self.capital_manager.record_trade_result(_result)

        except Exception as e:
            logger.error(str(e))
        finally:
            self.stop()

    def stop(self):
        """Stop the trading system gracefully"""
        self.is_running = False
        
        # Stop all active sequences
        self.capital_manager.force_stop_all_sequences()


if __name__ == '__main__':
    obj = SorosGaleSystem()
    obj.start()