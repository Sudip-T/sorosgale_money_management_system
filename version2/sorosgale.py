"""
Improved SorosGale System with comprehensive error handling, monitoring, and event management
"""
import logging
import pandas as pd
import sys
import signal
import os
from datetime import datetime, timedelta
from typing import Optional, Dict, List, Any, Callable
from dataclasses import dataclass, field
from pathlib import Path
import json
import yaml
from concurrent.futures import ThreadPoolExecutor
from threading import Event, Lock
import traceback

# Import our improved modules
from version2.models import (
    TradingConfig, Candle, TradeSignal, SignalType, TradeOutcome, 
    MomentumStrategy, SignalStrategy, SystemMetrics, ValidationError, 
    TradingException, BinaryTradeRecord, TradeDirection
)
from version2.capital_manager import SorosCapitalManager
from version2.trade_manager import TradeManager, SimulatedTradeExecutor

# Configure logging
logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s - %(name)s - %(levelname)s - %(message)s - [%(filename)s:%(lineno)d]',
    handlers=[
        logging.StreamHandler(sys.stdout),
        logging.FileHandler('sorosgale_system.log', mode='a')
    ]
)
logger = logging.getLogger(__name__)


@dataclass 
class SystemEvent:
    """System event for event-driven architecture"""
    event_type: str
    data: Dict[str, Any]
    timestamp: datetime = field(default_factory=datetime.now)
    source: str = "system"
    
    def to_dict(self) -> Dict[str, Any]:
        return {
            'event_type': self.event_type,
            'data': self.data,
            'timestamp': self.timestamp.isoformat(),
            'source': self.source
        }


class EventManager:
    """Event management system for decoupled communication"""
    
    def __init__(self):
        self._handlers: Dict[str, List[Callable]] = {}
        self._event_history: List[SystemEvent] = []
        self._max_history = 1000
        self._lock = Lock()
    
    def subscribe(self, event_type: str, handler: Callable[[SystemEvent], None]) -> None:
        """Subscribe to event type"""
        with self._lock:
            if event_type not in self._handlers:
                self._handlers[event_type] = []
            self._handlers[event_type].append(handler)
            logger.debug(f"Handler subscribed to event: {event_type}")
    
    def publish(self, event: SystemEvent) -> None:
        """Publish event to all subscribers"""
        with self._lock:
            try:
                # Add to history
                self._event_history.append(event)
                if len(self._event_history) > self._max_history:
                    self._event_history = self._event_history[-self._max_history:]
                
                # Notify handlers
                handlers = self._handlers.get(event.event_type, [])
                for handler in handlers:
                    try:
                        handler(event)
                    except Exception as e:
                        logger.error(f"Error in event handler for {event.event_type}: {e}")
                
                logger.debug(f"Event published: {event.event_type}")
                
            except Exception as e:
                logger.error(f"Error publishing event {event.event_type}: {e}")
    
    def get_recent_events(self, event_type: Optional[str] = None, 
                         limit: int = 50) -> List[SystemEvent]:
        """Get recent events"""
        with self._lock:
            events = self._event_history
            if event_type:
                events = [e for e in events if e.event_type == event_type]
            return events[-limit:] if events else []


class SystemMonitor:
    """System monitoring and health checks"""
    
    def __init__(self, event_manager: EventManager):
        self.event_manager = event_manager
        self.start_time = datetime.now()
        self.last_health_check = datetime.now()
        self.health_check_interval = 60  # seconds
        self.alerts_sent = set()
        
    def check_system_health(self, capital_manager: SorosCapitalManager, 
                          trade_manager: TradeManager) -> Dict[str, Any]:
        """Perform comprehensive system health check"""
        try:
            now = datetime.now()
            health_status = {
                'timestamp': now.isoformat(),
                'uptime_seconds': (now - self.start_time).total_seconds(),
                'overall_status': 'healthy',
                'issues': []
            }
            
            # Check capital manager
            try:
                capital_status = capital_manager.get_system_status()
                health_status['capital_manager'] = {
                    'status': 'healthy',
                    'current_balance': capital_status['current_balance'],
                    'active_sequences': capital_status['active_sequences'],
                    'circuit_breaker_open': capital_status['circuit_breaker_open']
                }
                
                # Check for issues
                if capital_status['current_balance'] <= 0:
                    health_status['issues'].append('Zero or negative balance')
                    health_status['overall_status'] = 'critical'
                
                if capital_status['circuit_breaker_open']:
                    health_status['issues'].append('Circuit breaker is open')
                    health_status['overall_status'] = 'warning'
                    
            except Exception as e:
                health_status['capital_manager'] = {'status': 'error', 'error': str(e)}
                health_status['issues'].append(f'Capital manager error: {e}')
                health_status['overall_status'] = 'critical'
            
            # Check trade manager
            try:
                trade_stats = trade_manager.statistics.to_dict()
                health_status['trade_manager'] = {
                    'status': 'healthy',
                    'executor_ready': trade_manager.executor.is_ready(),
                    'active_orders': len(trade_manager.active_orders),
                    'execution_success_rate': trade_stats['execution_success_rate']
                }
                
                if not trade_manager.executor.is_ready():
                    health_status['issues'].append('Trade executor not ready')
                    health_status['overall_status'] = 'warning'
                    
            except Exception as e:
                health_status['trade_manager'] = {'status': 'error', 'error': str(e)}
                health_status['issues'].append(f'Trade manager error: {e}')
                health_status['overall_status'] = 'critical'
            
            # Publish health event
            if health_status['issues']:
                self.event_manager.publish(SystemEvent(
                    event_type='system_health_warning',
                    data=health_status,
                    source='monitor'
                ))
            
            self.last_health_check = now
            return health_status
            
        except Exception as e:
            logger.error(f"Error in health check: {e}")
            return {
                'timestamp': datetime.now().isoformat(),
                'overall_status': 'error',
                'error': str(e)
            }
    
    def should_run_health_check(self) -> bool:
        """Check if health check should be run"""
        return (datetime.now() - self.last_health_check).total_seconds() >= self.health_check_interval


class DataLoader:
    """Enhanced data loading with validation"""
    
    @staticmethod
    def load_csv_data(file_path: str) -> pd.DataFrame:
        """Load and validate CSV data"""
        try:
            if not os.path.exists(file_path):
                raise FileNotFoundError(f"CSV file not found: {file_path}")
            
            # Load CSV
            df = pd.read_csv(file_path)
            logger.info(f"Loaded CSV with {len(df)} rows from {file_path}")
            
            # Validate required columns
            required_columns = ['datetime', 'open', 'close', 'low', 'high']
            missing_columns = [col for col in required_columns if col not in df.columns]
            
            if missing_columns:
                raise ValidationError(f"Missing required columns: {missing_columns}")
            
            # Convert and validate datetime
            try:
                df['datetime'] = pd.to_datetime(df['datetime'])
            except Exception as e:
                raise ValidationError(f"Invalid datetime format: {e}")
            
            # Validate numeric columns
            numeric_columns = ['open', 'close', 'low', 'high']
            for col in numeric_columns:
                try:
                    df[col] = pd.to_numeric(df[col], errors='coerce')
                    if df[col].isna().any():
                        logger.warning(f"Found NaN values in column {col}")
                        df = df.dropna(subset=[col])
                except Exception as e:
                    raise ValidationError(f"Invalid numeric data in column {col}: {e}")
            
            # Sort by datetime and reset index
            df = df.sort_values('datetime').reset_index(drop=True)
            
            # Validate price relationships
            invalid_rows = df[
                (df['high'] < df[['open', 'close']].max(axis=1)) |
                (df['low'] > df[['open', 'close']].min(axis=1))
            ]
            
            if len(invalid_rows) > 0:
                logger.warning(f"Found {len(invalid_rows)} rows with invalid price relationships")
                df = df[~df.index.isin(invalid_rows.index)]
            
            logger.info(f"Data validation completed. Final dataset: {len(df)} rows")
            return df
            
        except Exception as e:
            logger.error(f"Error loading CSV data: {e}")
            raise TradingException(f"Failed to load data: {e}")
    
    @staticmethod
    def load_config(config_path: str) -> TradingConfig:
        """Load configuration from file"""
        try:
            if not os.path.exists(config_path):
                logger.info(f"Config file not found: {config_path}, using defaults")
                return TradingConfig()
            
            with open(config_path, 'r') as f:
                if config_path.endswith('.yaml') or config_path.endswith('.yml'):
                    config_data = yaml.safe_load(f)
                else:
                    config_data = json.load(f)
            
            return TradingConfig(**config_data)
            
        except Exception as e:
            logger.error(f"Error loading config: {e}")
            logger.info("Using default configuration")
            return TradingConfig()


class SorosGaleSystem:
    """
    Enhanced SorosGale Trading System with comprehensive monitoring and error handling
    """
    
    def __init__(self, config_path: Optional[str] = None, 
                 strategy: Optional[SignalStrategy] = None):
        """Initialize the enhanced trading system"""
        try:
            # Load configuration
            self.config = DataLoader.load_config(config_path) if config_path else TradingConfig()
            
            # Initialize components
            self.event_manager = EventManager()
            self.capital_manager = SorosCapitalManager(self.config)
            self.trade_manager = TradeManager(self.config)
            self.monitor = SystemMonitor(self.event_manager)
            self.strategy = strategy or MomentumStrategy()
            
            # System state
            self.is_running = False
            self.is_paused = False
            self.shutdown_event = Event()
            self.data_df: Optional[pd.DataFrame] = None
            self.current_index = 0
            
            # Statistics
            self.processed_candles = 0
            self.signals_generated = 0
            self.trades_executed = 0
            self.system_start_time = datetime.now()
            
            # Threading
            self.executor = ThreadPoolExecutor(max_workers=2, thread_name_prefix="SorosGale")
            
            # Setup event handlers
            self._setup_event_handlers()
            
            # Setup signal handlers for graceful shutdown
            self._setup_signal_handlers()
            
            logger.info("SorosGale System initialized successfully", extra={
                'config': {
                    'initial_balance': self.config.initial_balance,
                    'soros_0_pct': self.config.soros_0_pct,
                    'strategy': self.strategy.get_strategy_name()
                }
            })
            
        except Exception as e:
            logger.error(f"Failed to initialize SorosGale System: {e}")
            raise TradingException(f"System initialization failed: {e}")
    
    def _setup_event_handlers(self) -> None:
        """Setup system event handlers"""
        try:
            # Trade completion events
            self.event_manager.subscribe('trade_completed', self._handle_trade_completed)
            self.event_manager.subscribe('sequence_completed', self._handle_sequence_completed)
            self.event_manager.subscribe('system_health_warning', self._handle_health_warning)
            
            logger.debug("Event handlers setup completed")
            
        except Exception as e:
            logger.error(f"Error setting up event handlers: {e}")
    
    def _setup_signal_handlers(self) -> None:
        """Setup signal handlers for graceful shutdown"""
        try:
            def signal_handler(signum, frame):
                logger.info(f"Received signal {signum}, initiating graceful shutdown...")
                self.shutdown()
            
            signal.signal(signal.SIGINT, signal_handler)
            signal.signal(signal.SIGTERM, signal_handler)
            
        except Exception as e:
            logger.warning(f"Could not setup signal handlers: {e}")
    
    def _handle_trade_completed(self, event: SystemEvent) -> None:
        """Handle trade completion event"""
        try:
            trade_data = event.data
            logger.info(f"Trade completed event handled: {trade_data.get('outcome', 'unknown')}")
            
        except Exception as e:
            logger.error(f"Error handling trade completed event: {e}")
    
    def _handle_sequence_completed(self, event: SystemEvent) -> None:
        """Handle sequence completion event"""
        try:
            sequence_data = event.data
            logger.info(f"Sequence {sequence_data.get('sequence_id')} completed")
            
        except Exception as e:
            logger.error(f"Error handling sequence completed event: {e}")
    
    def _handle_health_warning(self, event: SystemEvent) -> None:
        """Handle system health warning"""
        try:
            health_data = event.data
            logger.warning(f"System health warning: {health_data.get('issues', [])}")
            
            # Could implement alerting here (email, webhook, etc.)
            
        except Exception as e:
            logger.error(f"Error handling health warning: {e}")
    
    def load_data(self, file_path: str) -> bool:
        """Load trading data from CSV file"""
        try:
            self.data_df = DataLoader.load_csv_data(file_path)
            self.current_index = 0
            
            # Publish data loaded event
            self.event_manager.publish(SystemEvent(
                event_type='data_loaded',
                data={
                    'file_path': file_path,
                    'rows': len(self.data_df),
                    'date_range': {
                        'start': self.data_df['datetime'].min().isoformat(),
                        'end': self.data_df['datetime'].max().isoformat()
                    }
                }
            ))
            
            logger.info(f"Data loaded successfully: {len(self.data_df)} candles")
            return True
            
        except Exception as e:
            logger.error(f"Failed to load data: {e}")
            return False
    
    def start_trading(self) -> bool:
        """Start the trading system"""
        try:
            if self.is_running:
                logger.warning("System is already running")
                return False
            
            if self.data_df is None:
                logger.error("No data loaded. Cannot start trading.")
                return False
            
            # Validate system state
            is_valid, issues = self.capital_manager.validate_system_state()
            if not is_valid:
                logger.error(f"System validation failed: {issues}")
                return False
            
            self.is_running = True
            self.is_paused = False
            self.shutdown_event.clear()
            
            # Start main trading loop in executor
            self.executor.submit(self._trading_loop)
            
            # Publish system started event
            self.event_manager.publish(SystemEvent(
                event_type='system_started',
                data={'start_time': datetime.now().isoformat()}
            ))
            
            logger.info("SorosGale System started successfully")
            return True
            
        except Exception as e:
            logger.error(f"Failed to start trading system: {e}")
            self.is_running = False
            return False
    
    def pause_trading(self) -> bool:
        """Pause the trading system"""
        try:
            if not self.is_running:
                logger.warning("System is not running")
                return False
            
            self.is_paused = True
            
            self.event_manager.publish(SystemEvent(
                event_type='system_paused',
                data={'pause_time': datetime.now().isoformat()}
            ))
            
            logger.info("Trading system paused")
            return True
            
        except Exception as e:
            logger.error(f"Failed to pause system: {e}")
            return False
    
    def resume_trading(self) -> bool:
        """Resume the trading system"""
        try:
            if not self.is_running:
                logger.warning("System is not running")
                return False
            
            if not self.is_paused:
                logger.warning("System is not paused")
                return False
            
            self.is_paused = False
            
            self.event_manager.publish(SystemEvent(
                event_type='system_resumed',
                data={'resume_time': datetime.now().isoformat()}
            ))
            
            logger.info("Trading system resumed")
            return True
            
        except Exception as e:
            logger.error(f"Failed to resume system: {e}")
            return False
    
    def shutdown(self) -> None:
        """Gracefully shutdown the system"""
        try:
            logger.info("Initiating system shutdown...")
            
            self.is_running = False
            self.shutdown_event.set()
            
            # Stop all active sequences
            if hasattr(self, 'capital_manager'):
                stopped = self.capital_manager.force_stop_all_sequences()
                logger.info(f"Stopped {stopped} active sequences")
            
            # Shutdown executor
            self.executor.shutdown(wait=True, timeout=30)
            
            # Publish shutdown event
            self.event_manager.publish(SystemEvent(
                event_type='system_shutdown',
                data={'shutdown_time': datetime.now().isoformat()}
            ))
            
            logger.info("System shutdown completed")
            
        except Exception as e:
            logger.error(f"Error during shutdown: {e}")
    
    def _trading_loop(self) -> None:
        """Main trading loop"""
        try:
            logger.info("Trading loop started")
            
            while self.is_running and not self.shutdown_event.is_set():
                try:
                    # Check if paused
                    if self.is_paused:
                        self.shutdown_event.wait(1.0)
                        continue
                    
                    # Process next candle
                    if not self._process_next_candle():
                        logger.info("No more candles to process")
                        break
                    
                    # Health check
                    if self.monitor.should_run_health_check():
                        self.monitor.check_system_health(self.capital_manager, self.trade_manager)
                    
                    # Small delay to prevent overwhelming
                    self.shutdown_event.wait(0.1)
                    
                except Exception as e:
                    logger.error(f"Error in trading loop: {e}")
                    # Continue processing unless critical error
                    if "critical" in str(e).lower():
                        break
            
            logger.info("Trading loop ended")
            
        except Exception as e:
            logger.error(f"Critical error in trading loop: {e}")
            logger.error(traceback.format_exc())
        finally:
            self.is_running = False
    
    def _process_next_candle(self) -> bool:
        """Process the next candle in the data"""
        try:
            if self.current_index >= len(self.data_df):
                return False
            
            # Get current candle data
            row = self.data_df.iloc[self.current_index]
            candle = Candle.from_row(row)
            
            self.processed_candles += 1
            self.current_index += 1
            
            # Generate signal
            history = []  # Could maintain history if needed
            signal = self.strategy.generate_signal(candle, history)
            
            if signal.signal_type != SignalType.NONE:
                self.signals_generated += 1
                self._process_trading_signal(signal)
            
            # Process any pending trades
            self._process_pending_trades(candle)
            
            return True
            
        except Exception as e:
            logger.error(f"Error processing candle at index {self.current_index}: {e}")
            return True  # Continue processing
    
    def _process_trading_signal(self, signal: TradeSignal) -> None:
        """Process a trading signal"""
        try:
            # Check if we can start a new sequence
            if not self.capital_manager.can_start_new_sequence():
                logger.debug("Cannot start new sequence, skipping signal")
                return
            
            # Start new sequence
            sequence_id = self.capital_manager.start_new_sequence()
            if sequence_id is None:
                logger.warning("Failed to start new sequence")
                return
            
            # Get trade amount
            trade_amount = self.capital_manager.get_trade_amount(sequence_id)
            if trade_amount is None:
                logger.warning(f"Failed to get trade amount for sequence {sequence_id}")
                return
            
            # Create trade record
            expiry_time = signal.timestamp + timedelta(minutes=self.config.expiry_minutes)
            trade = BinaryTradeRecord(
                sequence_id=sequence_id,
                amount=trade_amount,
                direction=signal.direction,
                expiry_time=expiry_time,
                signal=signal
            )
            
            # Execute trade
            if self.trade_manager.executor.execute_order(trade):
                self.trades_executed += 1
                self.trade_manager.active_orders[trade.trade_id] = trade
                
                logger.info(f"Trade executed: {trade.trade_id}", extra={
                    'sequence_id': sequence_id,
                    'amount': trade_amount,
                    'direction': signal.direction.name
                })
                
                # Publish trade event
                self.event_manager.publish(SystemEvent(
                    event_type='trade_executed',
                    data={
                        'trade_id': trade.trade_id,
                        'sequence_id': sequence_id,
                        'amount': trade_amount,
                        'direction': signal.direction.name
                    }
                ))
            else:
                logger.error(f"Failed to execute trade for sequence {sequence_id}")
                
        except Exception as e:
            logger.error(f"Error processing trading signal: {e}")
    
    def _process_pending_trades(self, candle: Candle) -> None:
        """Process pending trades that may have expired"""
        try:
            current_time = candle.timestamp
            expired_trades = []
            
            for trade_id, trade in self.trade_manager.active_orders.items():
                if current_time >= trade.expiry_time:
                    expired_trades.append((trade_id, trade))
            
            for trade_id, trade in expired_trades:
                self._complete_trade(trade, candle)
                
        except Exception as e:
            logger.error(f"Error processing pending trades: {e}")
    
    def _complete_trade(self, trade: BinaryTradeRecord, result_candle: Candle) -> None:
        """Complete a trade with the result candle"""
        try:
            # Determine outcome
            from models import check_signal_outcome, calculate_payout
            
            outcome = check_signal_outcome(trade.direction, result_candle)
            net_pl = calculate_payout(trade.amount, outcome, self.config.payout_rate)
            
            # Complete the trade
            trade.complete(outcome, net_pl)
            
            # Remove from active orders
            if trade.trade_id in self.trade_manager.active_orders:
                del self.trade_manager.active_orders[trade.trade_id]
            
            # Add to completed orders
            self.trade_manager.completed_orders[trade.trade_id] = trade
            
            # Update statistics
            self.trade_manager.statistics.update(trade)
            
            # Record in capital manager
            result = self.capital_manager.record_trade_result(trade)
            
            logger.info(f"Trade completed: {trade.trade_id}", extra={
                'outcome': outcome.value,
                'net_pl': net_pl,
                'new_balance': result['balance_after']
            })
            
            # Publish completion event
            self.event_manager.publish(SystemEvent(
                event_type='trade_completed',
                data={
                    'trade_id': trade.trade_id,
                    'outcome': outcome.value,
                    'net_pl': net_pl,
                    'sequence_id': trade.sequence_id,
                    'sequence_completed': result.get('sequence_completed', False)
                }
            ))
            
        except Exception as e:
            logger.error(f"Error completing trade {trade.trade_id}: {e}")
    
    def get_system_status(self) -> Dict[str, Any]:
        """Get comprehensive system status"""
        try:
            uptime = datetime.now() - self.system_start_time
            
            return {
                'system': {
                    'is_running': self.is_running,
                    'is_paused': self.is_paused,
                    'uptime_seconds': uptime.total_seconds(),
                    'processed_candles': self.processed_candles,
                    'signals_generated': self.signals_generated,
                    'trades_executed': self.trades_executed
                },
                'capital_manager': self.capital_manager.get_system_status(),
                'trade_manager': self.trade_manager.statistics.to_dict(),
                'data_progress': {
                    'current_index': self.current_index,
                    'total_candles': len(self.data_df) if self.data_df is not None else 0,
                    'progress_pct': round((self.current_index / len(self.data_df)) * 100, 2) if self.data_df is not None else 0
                },
                'timestamp': datetime.now().isoformat()
            }
            
        except Exception as e:
            logger.error(f"Error getting system status: {e}")
            return {'error': str(e), 'timestamp': datetime.now().isoformat()}
    
    def export_results(self, output_dir: str = "results") -> Dict[str, str]:
        """Export system results and logs"""
        try:
            output_path = Path(output_dir)
            output_path.mkdir(exist_ok=True)
            
            timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
            files_created = {}
            
            # Export system status
            status_file = output_path / f"system_status_{timestamp}.json"
            with open(status_file, 'w') as f:
                json.dump(self.get_system_status(), f, indent=2)
            files_created['status'] = str(status_file)
            
            # Export capital manager state
            capital_file = output_path / f"capital_state_{timestamp}.json"
            with open(capital_file, 'w') as f:
                json.dump(self.capital_manager.export_state(), f, indent=2)
            files_created['capital_state'] = str(capital_file)
            
            # Export trade history
            trades_file = output_path / f"trade_history_{timestamp}.json"
            trade_data = {
                'completed_trades': [
                    {
                        'trade_id': trade.trade_id,
                        'sequence_id': trade.sequence_id,
                        'amount': trade.amount,
                        'direction': trade.direction.name,
                        'outcome': trade.outcome.value,
                        'net_pl': trade.net_pl,
                        'created_at': trade.created_at.isoformat(),
                        'executed_at': trade.executed_at.isoformat() if trade.executed_at else None,
                        'completed_at': trade.completed_at.isoformat() if trade.completed_at else None
                    } for trade in self.trade_manager.completed_orders.values()
                ]
            }
            with open(trades_file, 'w') as f:
                json.dump(trade_data, f, indent=2)
            files_created['trades'] = str(trades_file)
            
            # Export sequence history
            sequences_file = output_path / f"sequences_{timestamp}.json"
            with open(sequences_file, 'w') as f:
                json.dump(self.capital_manager.get_sequence_history(limit=100), f, indent=2)
            files_created['sequences'] = str(sequences_file)
            
            logger.info(f"Results exported to {output_dir}")
            return files_created
            
        except Exception as e:
            logger.error(f"Error exporting results: {e}")
            return {'error': str(e)}
    
    def __enter__(self):
        """Context manager entry"""
        return self
    
    def __exit__(self, exc_type, exc_val, exc_tb):
        """Context manager exit"""
        self.shutdown()
        if exc_type:
            logger.error(f"Exception in context manager: {exc_type.__name__}: {exc_val}")


# Main execution function
def main():
    """Main function to run the SorosGale system"""
    try:
        # Create system with default config
        system = SorosGaleSystem()
        
        # Load data (example path)
        data_file = "data/price_data.csv"  # Replace with actual path
        if not system.load_data(data_file):
            logger.error("Failed to load data")
            return
        
        # Start trading
        if system.start_trading():
            logger.info("Trading started. Press Ctrl+C to stop.")
            
            try:
                # Keep main thread alive
                while system.is_running:
                    system.shutdown_event.wait(1.0)
                    
                    # Print status periodically
                    if system.processed_candles > 0 and system.processed_candles % 100 == 0:
                        status = system.get_system_status()
                        capital_status = status['capital_manager']
                        logger.info(f"Status: Processed {system.processed_candles} candles, "
                                  f"Balance: ${capital_status['current_balance']:.2f}, "
                                  f"Active Sequences: {capital_status['active_sequences']}, "
                                  f"Total Profit: ${capital_status['total_profit']:.2f}")
                
            except KeyboardInterrupt:
                logger.info("Interrupted by user")
            finally:
                system.shutdown()
                # Export final results
                files = system.export_results()
                logger.info(f"Results exported: {list(files.keys())}")
        else:
            logger.error("Failed to start trading system")
    
    except Exception as e:
        logger.error(f"Critical error in main: {e}")
        logger.error(traceback.format_exc())


# Example usage with context manager
def run_backtest_example():
    """Example of running a backtest with context manager"""
    try:
        config = TradingConfig(
            initial_balance=1000.0,
            soros_0_pct=2.0,
            target_profit_pct=2.0,
            payout_rate=85.0,
            max_soros_levels=3,
            max_simultaneous_sequences=1,
            expiry_minutes=1
        )
        
        with SorosGaleSystem(strategy=MomentumStrategy()) as system:
            system.config = config
            system.capital_manager = SorosCapitalManager(config)
            system.trade_manager = TradeManager(config)
            
            # Load sample data
            if system.load_data("candles.csv"):
                system.start_trading()
                
                # Wait for completion or manual stop
                while system.is_running:
                    system.shutdown_event.wait(1.0)
                
                # Print final results
                final_status = system.get_system_status()
                capital_status = final_status['capital_manager']
                
                print("\n" + "="*50)
                print("BACKTEST RESULTS SUMMARY")
                print("="*50)
                print(f"Initial Balance: ${config.initial_balance:.2f}")
                print(f"Final Balance: ${capital_status['current_balance']:.2f}")
                print(f"Total Profit: ${capital_status['total_profit']:.2f}")
                print(f"Profit %: {capital_status['profit_percentage']:.2f}%")
                print(f"Max Drawdown: {capital_status['max_drawdown_pct']:.2f}%")
                print(f"Total Trades: {capital_status['total_trades']}")
                print(f"Win Rate: {capital_status['win_rate']:.2f}%")
                print(f"Sequences Completed: {capital_status['sequences_completed']}")
                print(f"Sequences Stopped: {capital_status['sequences_stopped']}")
                print("="*50)
                
    except Exception as e:
        logger.error(f"Error in backtest example: {e}")


if __name__ == "__main__":
    # Choose which function to run
    import sys
    
    if len(sys.argv) > 1 and sys.argv[1] == "example":
        run_backtest_example()
    else:
        main()