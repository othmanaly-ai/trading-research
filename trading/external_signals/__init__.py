"""External signals (display only): TradingView webhook alerts from the BullishAlgo indicator.

The receiver (`python -m trading.external_signals serve`) saves each alert; Trading City pulls them for display.
Nothing here imports broker or order code, and no alert may feed a strategy, a signal pipeline or an order.
"""
