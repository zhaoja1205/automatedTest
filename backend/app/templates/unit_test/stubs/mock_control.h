/*
 * stubs/mock_control.h — MockControl contract for the cdi_br24h128.c
 * unit-test harness (Module3.1.1).
 *
 * Shared (C/C++-safe) struct that drives every stubbed dependency:
 *   - I2C programmer lifecycle (Create/Destroy)
 *   - DevBlkCDII2CPgmrReadBlock result injection (the *_fail_on_call / *_ret /
 *     *_call_count triple is used together) plus per-call data injection
 *     (data1 for the first read, optional data2 for the verification read,
 *     so the EEPROM read-back compare branch can be driven both ways)
 *   - DevBlkCDII2CPgmrReadUint8 result injection (CheckPresence)
 *   - NvOsAlloc failure injection (once)
 *   - SIPL log recorder (observable error branches)
 *
 * This header contains NO UUT business logic — it models dependencies only.
 */
#ifndef STUB_MOCK_CONTROL_H
#define STUB_MOCK_CONTROL_H

#include <stdint.h>
#include <stddef.h>

/* NvMediaStatus comes from the real SDK header (keeps production values). */
#include "nvmedia_core.h"

/* Largest legal BR24H128 read is BR24H128_EEPROM_SIZE_BYTES = 4096 bytes. */
#define MOCK_I2C_READ_MAX  4096u
#define MOCK_LOG_MSG_MAX   256u

typedef struct {
    /* ---- I2C programmer lifecycle ---- */
    int i2c_pgmr_create_fail;   /* >0 → Create() returns NULL (once)    */
    int i2c_pgmr_create_count;
    int i2c_pgmr_destroy_count;

    /* ---- DevBlkCDII2CPgmrReadBlock ---- */
    NvMediaStatus i2c_read_ret;
    int i2c_read_fail_on_call;  /* fail on Nth call; 0 = never fail     */
    int i2c_read_call_count;
    uint8_t i2c_read_data[MOCK_I2C_READ_MAX];  /* data injected on read   */
    uint16_t i2c_read_len;      /* how many bytes to fill into buffer   */
    uint8_t i2c_read_data2[MOCK_I2C_READ_MAX]; /* data for the 2nd read   */
    int i2c_read_use_data2_on_call2; /* >0 → 2nd ReadBlock uses data2    */
    uint16_t i2c_read_last_addr; /* last address seen by ReadBlock       */
    uint16_t i2c_read_last_len;  /* last dataLen seen by ReadBlock       */

    /* ---- DevBlkCDII2CPgmrReadUint8 ---- */
    NvMediaStatus i2c_readu8_ret;
    int i2c_readu8_fail_on_call;
    int i2c_readu8_call_count;
    uint8_t i2c_readu8_data;    /* value injected into the 1-byte read  */

    /* ---- NvOsAlloc ---- */
    int alloc_fail;             /* next NvOsAlloc returns NULL, auto-reset */

    /* ---- SIPL log recorder ---- */
    char last_log_kind[32];
    char last_log_msg[MOCK_LOG_MSG_MAX];
    int log_count;
} MockControl;

#ifdef __cplusplus
extern "C" {
#endif

void mock_reset(void);
MockControl *mock_get(void);

void ut_sipl_log0(const char *kind, const char *msg);
void ut_sipl_log1(const char *kind, const char *msg, long v1);

#ifdef __cplusplus
}
#endif

/* Convenience macro so both C stubs and C++ tests share one control struct. */
#define g_mock (*mock_get())

#endif /* STUB_MOCK_CONTROL_H */
