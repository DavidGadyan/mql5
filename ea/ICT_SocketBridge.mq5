//+------------------------------------------------------------------+
//| ICT_SocketBridge.mq5                                              |
//| Socket server EA - bridges Python bot to MT5 via TCP              |
//| Drop this EA onto any chart in MT5. Python connects to port 5555. |
//+------------------------------------------------------------------+
#property copyright "ICT Bot"
#property version   "1.00"
#property strict

#include <Trade\Trade.mqh>

input int    ServerPort     = 5555;     // TCP port for Python connection
input int    MagicNumber    = 123456;   // Magic number for orders
input int    MaxSlippage    = 20;       // Max slippage in points

int serverSocket = INVALID_HANDLE;
int clientSocket = INVALID_HANDLE;
CTrade trade;

//+------------------------------------------------------------------+
int OnInit()
{
   trade.SetExpertMagicNumber(MagicNumber);
   trade.SetDeviationInPoints(MaxSlippage);
   trade.SetTypeFilling(ORDER_FILLING_IOC);

   // Create server socket
   serverSocket = SocketCreate();
   if(serverSocket == INVALID_HANDLE)
   {
      Print("ERROR: Failed to create socket: ", GetLastError());
      return INIT_FAILED;
   }

   if(!SocketBind(serverSocket, "0.0.0.0", ServerPort))
   {
      Print("ERROR: Failed to bind to port ", ServerPort, ": ", GetLastError());
      SocketClose(serverSocket);
      return INIT_FAILED;
   }

   if(!SocketListen(serverSocket, 1))
   {
      Print("ERROR: Failed to listen: ", GetLastError());
      SocketClose(serverSocket);
      return INIT_FAILED;
   }

   Print("Socket server started on port ", ServerPort);
   Print("Waiting for Python bot connection...");

   // Allow WebRequest for socket operations
   EventSetMillisecondTimer(100);

   return INIT_SUCCEEDED;
}

//+------------------------------------------------------------------+
void OnDeinit(const int reason)
{
   EventKillTimer();
   if(clientSocket != INVALID_HANDLE)
      SocketClose(clientSocket);
   if(serverSocket != INVALID_HANDLE)
      SocketClose(serverSocket);
   Print("Socket server stopped");
}

//+------------------------------------------------------------------+
void OnTimer()
{
   // Accept new connections
   if(clientSocket == INVALID_HANDLE)
   {
      clientSocket = SocketAccept(serverSocket, 10);
      if(clientSocket != INVALID_HANDLE)
         Print("Python bot connected!");
   }

   if(clientSocket == INVALID_HANDLE)
      return;

   // Check for incoming data
   if(!SocketIsReadable(clientSocket))
      return;

   // Read request
   string request = SocketReadString(clientSocket);
   if(StringLen(request) == 0)
   {
      // Client disconnected
      Print("Python bot disconnected");
      SocketClose(clientSocket);
      clientSocket = INVALID_HANDLE;
      return;
   }

   // Process request and send response
   string response = ProcessRequest(request);
   SendResponse(response);
}

//+------------------------------------------------------------------+
string SocketReadString(int socket)
{
   uchar buf[];
   string result = "";
   int totalRead = 0;

   // Read until newline
   while(true)
   {
      uchar ch[];
      int received = SocketRead(socket, ch, 1, 50);
      if(received <= 0)
         break;
      if(ch[0] == '\n')
         break;
      result += CharToString(ch[0]);
      totalRead++;
      if(totalRead > 4096)
         break;
   }

   return result;
}

//+------------------------------------------------------------------+
void SendResponse(string response)
{
   if(clientSocket == INVALID_HANDLE)
      return;

   response += "\n";
   uchar buf[];
   StringToCharArray(response, buf, 0, StringLen(response));
   SocketSend(clientSocket, buf, ArraySize(buf));
}

//+------------------------------------------------------------------+
string ProcessRequest(string request)
{
   // Protocol: CMD|PARAM1|PARAM2|...
   // Responses: OK|DATA or ERROR|MESSAGE

   string parts[];
   int count = StringSplit(request, '|', parts);

   if(count == 0)
      return "ERROR|Empty request";

   string cmd = parts[0];
   StringTrimRight(cmd);
   StringTrimLeft(cmd);

   if(cmd == "PING")
      return "OK|PONG";

   if(cmd == "ACCOUNT")
      return GetAccountInfo();

   if(cmd == "BARS")
      return GetBars(parts, count);

   if(cmd == "TICK")
      return GetTick(parts, count);

   if(cmd == "SPREAD")
      return GetSpread(parts, count);

   if(cmd == "SYMBOL_INFO")
      return GetSymbolInfo(parts, count);

   if(cmd == "ORDER_OPEN")
      return OpenOrder(parts, count);

   if(cmd == "ORDER_MODIFY")
      return ModifyOrder(parts, count);

   if(cmd == "ORDER_CLOSE")
      return CloseOrder(parts, count);

   if(cmd == "POSITIONS")
      return GetPositions(parts, count);

   return "ERROR|Unknown command: " + cmd;
}

//+------------------------------------------------------------------+
string GetAccountInfo()
{
   double balance = AccountInfoDouble(ACCOUNT_BALANCE);
   double equity = AccountInfoDouble(ACCOUNT_EQUITY);
   double margin_free = AccountInfoDouble(ACCOUNT_MARGIN_FREE);
   string currency = AccountInfoString(ACCOUNT_CURRENCY);

   return StringFormat("OK|%.2f|%.2f|%.2f|%s", balance, equity, margin_free, currency);
}

//+------------------------------------------------------------------+
string GetTick(string &parts[], int count)
{
   if(count < 2)
      return "ERROR|Usage: TICK|SYMBOL";

   string symbol = parts[1];
   StringTrimRight(symbol);
   StringTrimLeft(symbol);

   MqlTick tick;
   if(!SymbolInfoTick(symbol, tick))
      return "ERROR|Failed to get tick for " + symbol;

   return StringFormat("OK|%.5f|%.5f|%d", tick.bid, tick.ask, (long)tick.time);
}

//+------------------------------------------------------------------+
string GetSpread(string &parts[], int count)
{
   if(count < 2)
      return "ERROR|Usage: SPREAD|SYMBOL";

   string symbol = parts[1];
   StringTrimRight(symbol);
   StringTrimLeft(symbol);

   long spread = SymbolInfoInteger(symbol, SYMBOL_SPREAD);
   return StringFormat("OK|%d", spread);
}

//+------------------------------------------------------------------+
string GetSymbolInfo(string &parts[], int count)
{
   if(count < 2)
      return "ERROR|Usage: SYMBOL_INFO|SYMBOL";

   string symbol = parts[1];
   StringTrimRight(symbol);
   StringTrimLeft(symbol);

   if(!SymbolInfoInteger(symbol, SYMBOL_EXIST))
      return "ERROR|Symbol not found: " + symbol;

   double point = SymbolInfoDouble(symbol, SYMBOL_POINT);
   int digits = (int)SymbolInfoInteger(symbol, SYMBOL_DIGITS);
   double contract_size = SymbolInfoDouble(symbol, SYMBOL_TRADE_CONTRACT_SIZE);
   double tick_value = SymbolInfoDouble(symbol, SYMBOL_TRADE_TICK_VALUE);
   double tick_size = SymbolInfoDouble(symbol, SYMBOL_TRADE_TICK_SIZE);
   double vol_min = SymbolInfoDouble(symbol, SYMBOL_VOLUME_MIN);
   double vol_max = SymbolInfoDouble(symbol, SYMBOL_VOLUME_MAX);
   double vol_step = SymbolInfoDouble(symbol, SYMBOL_VOLUME_STEP);

   return StringFormat("OK|%.10f|%d|%.2f|%.5f|%.10f|%.2f|%.2f|%.2f",
                        point, digits, contract_size, tick_value, tick_size,
                        vol_min, vol_max, vol_step);
}

//+------------------------------------------------------------------+
string GetBars(string &parts[], int count)
{
   // BARS|SYMBOL|TIMEFRAME|COUNT
   if(count < 4)
      return "ERROR|Usage: BARS|SYMBOL|TIMEFRAME|COUNT";

   string symbol = parts[1];
   StringTrimRight(symbol);
   StringTrimLeft(symbol);

   string tf_str = parts[2];
   StringTrimRight(tf_str);
   StringTrimLeft(tf_str);

   int bar_count = (int)StringToInteger(parts[3]);
   if(bar_count <= 0 || bar_count > 5000)
      bar_count = 100;

   ENUM_TIMEFRAMES tf = StringToTimeframe(tf_str);

   MqlRates rates[];
   int copied = CopyRates(symbol, tf, 0, bar_count, rates);
   if(copied <= 0)
      return "ERROR|Failed to get bars: " + IntegerToString(GetLastError());

   // Format: OK|count|time,o,h,l,c,v;time,o,h,l,c,v;...
   string data = StringFormat("OK|%d|", copied);

   for(int i = 0; i < copied; i++)
   {
      if(i > 0)
         data += ";";
      data += StringFormat("%d,%.5f,%.5f,%.5f,%.5f,%d",
                           (long)rates[i].time,
                           rates[i].open, rates[i].high,
                           rates[i].low, rates[i].close,
                           rates[i].tick_volume);
   }

   return data;
}

//+------------------------------------------------------------------+
ENUM_TIMEFRAMES StringToTimeframe(string tf)
{
   if(tf == "M1")  return PERIOD_M1;
   if(tf == "M3")  return PERIOD_M3;
   if(tf == "M5")  return PERIOD_M5;
   if(tf == "M15") return PERIOD_M15;
   if(tf == "M30") return PERIOD_M30;
   if(tf == "H1")  return PERIOD_H1;
   if(tf == "H4")  return PERIOD_H4;
   if(tf == "D1")  return PERIOD_D1;
   return PERIOD_M15; // default
}

//+------------------------------------------------------------------+
string OpenOrder(string &parts[], int count)
{
   // ORDER_OPEN|SYMBOL|TYPE|LOT|SL|TP
   if(count < 6)
      return "ERROR|Usage: ORDER_OPEN|SYMBOL|TYPE|LOT|SL|TP";

   string symbol = parts[1];
   StringTrimRight(symbol);
   StringTrimLeft(symbol);

   string type_str = parts[2];
   StringTrimRight(type_str);
   StringTrimLeft(type_str);

   double lot = StringToDouble(parts[3]);
   double sl = StringToDouble(parts[4]);
   double tp = StringToDouble(parts[5]);

   // Ensure symbol is selected
   SymbolSelect(symbol, true);

   bool result = false;
   if(type_str == "BUY")
   {
      double ask = SymbolInfoDouble(symbol, SYMBOL_ASK);
      result = trade.Buy(lot, symbol, ask, sl, tp, "ICT_BOT");
   }
   else if(type_str == "SELL")
   {
      double bid = SymbolInfoDouble(symbol, SYMBOL_BID);
      result = trade.Sell(lot, symbol, bid, sl, tp, "ICT_BOT");
   }
   else
      return "ERROR|Invalid type: " + type_str;

   if(!result)
      return StringFormat("ERROR|Order failed: %d - %s",
                          trade.ResultRetcode(),
                          trade.ResultRetcodeDescription());

   ulong ticket = trade.ResultOrder();
   double price = trade.ResultPrice();

   return StringFormat("OK|%d|%.5f", ticket, price);
}

//+------------------------------------------------------------------+
string ModifyOrder(string &parts[], int count)
{
   // ORDER_MODIFY|TICKET|SL|TP
   if(count < 4)
      return "ERROR|Usage: ORDER_MODIFY|TICKET|SL|TP";

   ulong ticket = (ulong)StringToInteger(parts[1]);
   double sl = StringToDouble(parts[2]);
   double tp = StringToDouble(parts[3]);

   if(!trade.PositionModify(ticket, sl, tp))
      return StringFormat("ERROR|Modify failed: %d - %s",
                          trade.ResultRetcode(),
                          trade.ResultRetcodeDescription());

   return "OK|Modified";
}

//+------------------------------------------------------------------+
string CloseOrder(string &parts[], int count)
{
   // ORDER_CLOSE|TICKET
   if(count < 2)
      return "ERROR|Usage: ORDER_CLOSE|TICKET";

   ulong ticket = (ulong)StringToInteger(parts[1]);

   if(!trade.PositionClose(ticket, MaxSlippage))
      return StringFormat("ERROR|Close failed: %d - %s",
                          trade.ResultRetcode(),
                          trade.ResultRetcodeDescription());

   return "OK|Closed";
}

//+------------------------------------------------------------------+
string GetPositions(string &parts[], int count)
{
   // POSITIONS or POSITIONS|SYMBOL
   string filter_symbol = "";
   if(count >= 2)
   {
      filter_symbol = parts[1];
      StringTrimRight(filter_symbol);
      StringTrimLeft(filter_symbol);
   }

   int total = PositionsTotal();
   string data = "";
   int found = 0;

   for(int i = 0; i < total; i++)
   {
      ulong ticket = PositionGetTicket(i);
      if(ticket == 0)
         continue;

      if(PositionGetInteger(POSITION_MAGIC) != MagicNumber)
         continue;

      string sym = PositionGetString(POSITION_SYMBOL);
      if(filter_symbol != "" && sym != filter_symbol)
         continue;

      if(found > 0)
         data += ";";

      data += StringFormat("%d,%s,%d,%.2f,%.5f,%.5f,%.5f,%.2f,%d",
                           ticket,
                           sym,
                           PositionGetInteger(POSITION_TYPE),
                           PositionGetDouble(POSITION_VOLUME),
                           PositionGetDouble(POSITION_PRICE_OPEN),
                           PositionGetDouble(POSITION_SL),
                           PositionGetDouble(POSITION_TP),
                           PositionGetDouble(POSITION_PROFIT),
                           PositionGetInteger(POSITION_TIME));
      found++;
   }

   return StringFormat("OK|%d|%s", found, data);
}

//+------------------------------------------------------------------+
void OnTick()
{
   // Nothing needed here - all work is done in OnTimer
}
//+------------------------------------------------------------------+
