#ifndef SOLBREAKER_LOG_H
#define SOLBREAKER_LOG_H

#include "win32_min.h"

void sb_log_init(const char *client_dir);
void sb_log_str(const char *msg);
void sb_log_kv_hex(const char *prefix, uint32_t value);
void sb_log_kv_u64(const char *prefix, uint64_t value);
void sb_log_kv_int(const char *prefix, int32_t value);
void sb_log_pair(const char *prefix, const char *value);

#endif
