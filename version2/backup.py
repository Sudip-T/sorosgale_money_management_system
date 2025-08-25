# """
# Improved SorosGale System with comprehensive error handling, monitoring, and event management
# """
# import logging
# import pandas as pd
# import sys
# import signal
# import os
# from datetime import datetime, timedelta
# from typing import Optional, Dict, List, Any, Callable
# from dataclasses import dataclass, field
# from pathlib import Path
# import json
# import yaml
# from concurrent.futures import ThreadPoolExecutor
# from threading import Event, Lock
# import traceback

# # Import our improved modules
# from models import (
#     TradingConfig, Candle, TradeSignal, SignalType, TradeOutcome, 
#     MomentumStrategy, SignalStrategy, SystemMetrics, ValidationError, 
#     TradingException
# )
# from soroscapital import SorosCapitalManager
# from trading import TradeManager, SimulatedTradeExecutor

# # Configure logging
# logging.basicConfig(
#     level=logging.INFO,
#     format='%(asctime)s - %(name)s - %(levelname)s - %(message)s - [%(filename)s:%(lineno)d]',
#     handlers=[
#         logging.StreamHandler(sys.stdout),
#         logging.FileHandler('sorosgale_system.log', mode='a')
#     ]
# )
# logger = logging.getLogger(__name__)


# @dataclass 
# class SystemEvent:
#     """System event for event-driven architecture"""
#     event_type: str
#     data: Dict[str, Any]
#     timestamp: datetime = field(default_factory=datetime.now)
#     source: str = "system"
    
#     def to_dict(self) -> Dict[str, Any]:
#         return {
#             'event_type': self.event_type,
#             'data': self.data,
#             'timestamp': self.timestamp.isoformat(),
#             'source': self.source
#         }


# class EventManager:
#     """Event management system for decoupled communication"""
    
#     def __init__(self):
#         self._handlers: Dict[str, List[Callable]] = {}
#         self._event_history: List[SystemEvent] = []
#         self._max_history = 1000
#         self._lock = Lock()
    
#     def subscribe(self, event_type: str, handler: Callable[[SystemEvent], None]) -> None:
#         """Subscribe to event type"""
#         with self._lock:
#             if event_type not in self._handlers:
#                 self._handlers[event_type] = []
#             self._handlers[event_type].append(handler)
#             logger.debug(f"Handler subscribed to event: {event_type}")
    
#     def publish(self, event: SystemEvent) -> None:
#         """Publish event to all subscribers"""
#         with self._lock:
#             try:
#                 # Add to history
#                 self._event_history.append(event)
#                 if len(self._event_history) > self._max_history:
#                     self._event_history = self._event_history[-self._max_history:]
                
#                 # Notify handlers
#                 handlers = self._handlers.get(event.event_type, [])
#                 for handler in handlers:
#                     try:
#                         handler(event)
#                     except Exception as e:
#                         logger.error(f"Error in event handler for {event.event_type}: {e}")
                
#                 logger.debug(f"Event published: {event.event_type}")
                
#             except Exception as e:
#                 logger.error(f"Error publishing event {event.event_type}: {e}")
    
#     def get_recent_events(self, event_type: Optional[str] = None, 
#                          limit: int = 50) -> List[SystemEvent]:
#         """Get recent events"""
#         with self._lock:
#             events = self._event_history
#             if event_type:
#                 events = [e for e in events if e.event_type == event_type]
#             return events[-limit:] if events else []


# class SystemMonitor:
#     """System monitoring and health checks"""
    
#     def __init__(self, event_manager: EventManager):
#         self.event_manager = event_manager
#         self.start_time = datetime.now()
#         self.last_health_check = datetime.now()
#         self.health_check_interval = 60  # seconds
#         self.alerts_sent = set()
        
#     def check_system_health(self, capital_manager: SorosCapitalManager, 
#                           trade_manager: TradeManager) -> Dict[str, Any]:
#         """Perform comprehensive system health check"""
#         try:
#             now = datetime.now()
#             health_status = {
#                 'timestamp': now.isoformat(),
#                 'uptime_seconds': (now - self.start_time).total_seconds(),
#                 'overall_status': 'healthy',
#                 'issues': []
#             }
            
#             # Check capital manager
#             try:
#                 capital_status = capital_manager.get_system_status()
#                 health_status['capital_manager'] = {
#                     'status': 'healthy',
#                     'current_balance': capital_status['current_balance'],
#                     'active_sequences': capital_status['active_sequences'],
#                     'circuit_breaker_open': capital_status['circuit_breaker_open']
#                 }
                
#                 # Check for issues
#                 if capital_status['current_balance'] <= 0:
#                     health_status['issues'].append('Zero or negative balance')
#                     health_status['overall_status'] = 'critical'
                
#                 if capital_status['circuit_breaker_open']:
#                     health_status['issues'].append('Circuit breaker is open')
#                     health_status['overall_status'] = 'warning'
                    
#             except Exception as e:
#                 health_status['capital_manager'] = {'status': 'error', 'error': str(e)}
#                 health_status['issues'].append(f'Capital manager error: {e}')
#                 health_status['overall_status'] = 'critical'
            
#             # Check trade manager
#             try:
#                 trade_health = trade_manager.get_system_health()
#                 health_status['trade_manager'] = trade_health
                
#                 if not trade_health.get('executor_ready', False):
#                     health_status['issues'].append('Trade executor not ready')
#                     health_status['overall_status'] = 'warning'
                    
#             except Exception as e:
#                 health_status['trade_manager'] = {'status': 'error', 'error': str(e)}
#                 health_status['issues'].append(f'Trade manager error: {e}')
#                 health_status['overall_status'] = 'critical'
            
#             # Publish health event
#             if health_status['issues']:
#                 self.event_manager.publish(SystemEvent(
#                     event_type='system_health_warning',
#                     data=health_status,
#                     source='monitor'
#                 ))
            
#             self.last_health_check = now
#             return health_status
            
#         except Exception as e:
#             logger.error(f"Error in health check: {e}")
#             return {
#                 'timestamp': datetime.now().isoformat(),
#                 'overall_status': 'error',
#                 'error': str(e)
#             }
    
#     def should_run_health_check(self) -> bool:
#         """Check if health check should be run"""
#         return (datetime.now() - self.last_health_check).total_seconds() >= self.health_check_interval


# class DataLoader:
#     """Enhanced data loading with validation"""
    
#     @staticmethod
#     def load_csv_data(file_path: str) -> pd.DataFrame:
#         """Load and validate CSV data"""
#         try:
#             if not os.path.exists(file_path):
#                 raise FileNotFoundError(f"CSV file not found: {file_path}")
            
#             # Load CSV
#             df = pd.read_csv(file_path)
#             logger.info(f"Loaded CSV with {len(df)} rows from {file_path}")
            
#             # Validate required columns
#             required_columns = ['datetime', 'open', 'close', 'low', 'high']
#             missing_columns = [col for col in required_columns if col not in df.columns]
            
#             if missing_columns:
#                 raise ValidationError(f"Missing required columns: {missing_columns}")
            
#             # Convert and validate datetime
#             try:
#                 df['datetime'] = pd.to_datetime(df['datetime'])
#             except Exception as e:
#                 raise ValidationError(f"Invalid datetime format: {e}")
            
#             # Validate numeric columns
#             numeric_columns = ['open', 'close', 'low', 'high']
#             for col in numeric_columns:
#                 try:
#                     df[col] = pd.to_numeric(df[col], errors='coerce')
#                     if df[col].isna().any():
#                         logger.warning(f"Found NaN values in column {col}")
#                         df = df.dropna(subset=[col])
#                 except Exception as e:
#                     raise ValidationError(f"Invalid numeric data in column {col}: {e}")
            
#             # Sort by datetime and reset index
#             df = df.sort_values('datetime').reset_index(drop=True)
            
#             # Validate price relationships
#             invalid_rows = df[
#                 (df['high'] < df[['open', 'close']].max(axis=1)) |
#                 (df['low'] > df[['open', 'close']].min(axis=1))
#             ]
            
#             if len(invalid_rows) > 0:
#                 logger.warning(f"Found {len(invalid_rows)} rows with invalid price relationships")
#                 df = df[~df.index.isin(invalid_rows.index)]
            
#             logger.info(f"Data validation completed. Final dataset: {len(df)} rows")
#             return df
            
#         except Exception as e:
#             logger.error(f"Error loading CSV data: {e}")
#             raise TradingException(f"Failed to load data: {e}")
    
#     @staticmethod
#     def load_config(config_path: str) -> TradingConfig:
#         """Load configuration from file"""
#         try:
#             if not os.path.exists(config_path):
#                 logger.info(f"Config file not found: {config_path}, using defaults")
#                 return TradingConfig()
            
#             with open(config_path, 'r') as f:
#                 if config_path.endswith('.yaml') or config_path.endswith('.yml'):
#                     config_data = yaml.safe_load(f)
#                 else:
#                     config_data = json.load(f)
            
#             return TradingConfig(**config_data)
            
#         except Exception as e:
#             logger.error(f"Error loading config: {e}")
#             logger.info("Using default configuration")
#             return TradingConfig()


# class SorosGaleSystem:
#     """
#     Enhanced SorosGale Trading System with comprehensive monitoring and error handling
#     """
    
#     def __init__(self, config_path: Optional[str] = None, 
#                  strategy: Optional[SignalStrategy] = None):
#         """Initialize the enhanced trading system"""
#         try:
#             # Load configuration
#             self.config = DataLoader.load_config(config_path) if config_path else TradingConfig()
            
#             # Initialize components