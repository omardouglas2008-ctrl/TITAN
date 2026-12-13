//+------------------------------------------------------------------+
//| TITAN — version and identity constants                           |
//+------------------------------------------------------------------+
#ifndef TITAN_VERSION_MQH
#define TITAN_VERSION_MQH

#define TITAN_VERSION        "0.1.0-phase1"
#define TITAN_BRIDGE_SCHEMA  1
// Magic numbers: base + strategy number (1..7). TITAN only ever touches
// positions/orders whose magic is inside [TITAN_MAGIC_BASE, TITAN_MAGIC_BASE+99].
#define TITAN_MAGIC_BASE     7700000
#define TITAN_MAGIC_MAX      7700099
#define TITAN_COMMON_DIR     "TITAN"

bool TitanIsOwnMagic(const long magic)
  {
   return(magic >= TITAN_MAGIC_BASE && magic <= TITAN_MAGIC_MAX);
  }

#endif
